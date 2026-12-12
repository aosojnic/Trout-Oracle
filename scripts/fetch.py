#!/usr/bin/env python3
"""Trout Oracle data fetcher. No AI: plain HTTP requests to Environment and
Climate Change Canada's public data server (dd.weather.gc.ca).

Writes site/data.json with three parts the page reads:
  weather: Environment Canada city forecasts + current observations (15 areas)
  flow:    Water Survey of Canada real-time gauges (10 rivers)
  rain:    reserved (hourly series); forecast rain amounts live in weather logs

Run: python3 scripts/fetch.py   (standard library only)
"""
import csv, io, json, os, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "data.json")
UA = {"User-Agent": "trout-oracle-data/1.0 (hobby fishing page)"}
DD = "https://dd.weather.gc.ca/today"

# area key -> (display place, EC site names to try, approx lat, lon)
AREAS = {  # same places and coordinates as the AI refresh task
    "mississauga": ("Mississauga", ["Mississauga"], 43.590, -79.645),
    "toronto": ("Toronto", ["Toronto"], 43.700, -79.420),
    "oakville": ("Oakville", ["Oakville"], 43.450, -79.680),
    "ajax": ("Ajax", ["Ajax"], 43.850, -79.030),
    "newcastle": ("Newcastle", ["Newcastle"], 43.920, -78.590),
    "porthope": ("Port Hope", ["Port Hope"], 43.950, -78.290),
    "caledonia": ("Caledonia", ["Caledonia"], 43.070, -79.950),
    "haldimand": ("Caledonia (Haldimand County)", ["Caledonia"], 43.070, -79.950),
    "simcoe": ("Simcoe", ["Simcoe"], 42.840, -80.300),
    "tillsonburg": ("Tillsonburg", ["Tillsonburg"], 42.860, -80.730),
    "brantford": ("Brantford", ["Brantford"], 43.139, -80.262),
    "burlington": ("Burlington", ["Burlington"], 43.330, -79.800),
    "dundas": ("Dundas", ["Dundas"], 43.270, -79.950),
    "georgetown": ("Georgetown", ["Georgetown"], 43.650, -79.920),
    # the AI-pulled Pine Grove page carried the Simcoe forecast word for word (station Delhi)
    "pinegrove": ("Walsingham (Pine Grove, Norfolk)", ["Simcoe"], 42.640, -80.530),
}

log_lines = []
# per-source status for the page's Data status panel: {group: {key: {name, ok, last, err}}}
STATUS = {"weather": {}, "flow": {}, "rain": {}}
PREV_STATUS = {}
def mark(group, key, name, ok, err=None, extra=None):
    now = iso_utc(datetime.now(timezone.utc))
    old = (PREV_STATUS.get(group) or {}).get(key) or {}
    rec = {"name": name, "ok": ok, "checked": now, "last": now if ok else old.get("last"), "err": None if ok else str(err)[:160]}
    if extra:
        rec.update(extra)
    STATUS[group][key] = rec

def log(*a):
    s = " ".join(str(x) for x in a)
    log_lines.append(s)
    print(s, flush=True)

def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))

def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None

def iso_utc(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# ---------------------------------------------------------------- weather
def site_list():
    raw = get(DD + "/citypage_weather/docs/site_list_towns_en.csv").decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(raw)))
    hi = next(i for i, r in enumerate(rows) if r and r[0].strip() == "Codes")  # first line is a title
    hdr = [h.strip() for h in rows[hi]]
    out = []
    for r in rows[hi + 1:]:
        if len(r) < len(hdr):
            continue
        d = dict(zip(hdr, r))
        def coord(v):
            m = re.match(r"([\d.]+)([NSEW])", (v or "").strip())
            if not m:
                return None
            x = float(m.group(1))
            return -x if m.group(2) in "SW" else x
        d["lat"], d["lon"] = coord(d.get("Latitude")), coord(d.get("Longitude"))
        out.append(d)
    return out

def pick_site(sites, names, lat, lon):
    on = [s for s in sites if s.get("Province Codes") == "ON"]
    for n in names:
        for s in on:
            if s.get("English Names", "").strip().lower() == n.lower():
                return s
    log("  no site named", names, "- using nearest to", lat, lon)
    best = min((s for s in on if s["lat"] is not None),
               key=lambda s: (s["lat"] - lat) ** 2 + ((s["lon"] - lon) * 0.73) ** 2)
    return best

_listing = {}
def latest_file(code):
    now = datetime.now(timezone.utc)
    for back in range(4):
        hh = (now - timedelta(hours=back)).strftime("%H")
        url = f"{DD}/citypage_weather/ON/{hh}/"
        if url not in _listing:
            try:
                _listing[url] = get(url).decode("utf-8", "replace")
            except Exception as e:
                _listing[url] = ""
        m = sorted(re.findall(rf'href="([^"]*MSC_CitypageWeather_{code}_en\.xml)"', _listing[url]), reverse=True)
        if m:
            return url + m[0]
    return None

def local_dt(el):
    """<dateTime zone="EST" UTCOffset="-5"> with year/month/day/hour/minute -> aware datetime."""
    if el is None:
        return None
    try:
        off = int(float(el.get("UTCOffset", "0")))
        y, mo, d = int(el.findtext("year")), int(el.findtext("month")), int(el.findtext("day"))
        h, mi = int(el.findtext("hour") or 0), int(el.findtext("minute") or 0)
        return datetime(y, mo, d, h, mi, tzinfo=timezone(timedelta(hours=off)))
    except Exception:
        return None

def find_local(parent, name):
    if parent is None:
        return None
    for el in parent.findall("dateTime"):
        if el.get("name") == name and el.get("zone") != "UTC":
            return el
    return None

SNOW = re.compile(r"amount\s+(\d+)(?:\s+to\s+(\d+))?\s*cm", re.I)
AMT = re.compile(r"(?:rainfall\s+)?amount\s+(\d+)(?:\s+to\s+(\d+))?\s*mm", re.I)

DROP = re.compile(r"^(wind|winds|high|low|temperature|temperatures|uv index|wind chill|humidex|amount|rainfall amount|snowfall amount|risk of|local amount)", re.I)

def sky_text(text):
    """Weather words of a forecast period (like the AI version): keep sky and precipitation
    sentences, drop wind, temperature, UV and amount sentences. 'Risk of' (freezing drizzle,
    thunderstorms) is kept separately because it matters for scoring."""
    keep = []
    for sent in re.split(r"(?<=\.)\s+", text.strip()):
        st = sent.strip().rstrip(".")
        if not st:
            continue
        if st.lower().startswith("risk of"):
            keep.append(st)
        elif not DROP.match(st):
            keep.append(st)
    return ". ".join(keep)

def parse_city(xml_bytes, place):
    t = ET.fromstring(xml_bytes)
    cc = t.find("currentConditions")
    fg = t.find("forecastGroup")
    issued = local_dt(find_local(fg, "forecastIssue"))
    obs = local_dt(find_local(cc, "observation")) if cc is not None else None
    loc = {
        "place": place,
        "station": (cc.findtext("station") or "").strip() if cc is not None else "",
        "condition": ((cc.findtext("condition") or "").strip() or "Not observed") if cc is not None else "Not observed",
        "tempC": num(cc.findtext("temperature")) if cc is not None else None,
        "pressureKpa": num(cc.findtext("pressure")) if cc is not None else None,
        "tendency": (cc.find("pressure").get("tendency") if cc is not None and cc.find("pressure") is not None else None) or None,
        "windKmh": num(cc.findtext("wind/speed")) if cc is not None else None,
        "gustKmh": num(cc.findtext("wind/gust")) if cc is not None else None,
        "windDir": (cc.findtext("wind/direction") or "").strip() or None if cc is not None else None,
        "observed": obs.isoformat() if obs else None,
        "issued": issued.isoformat() if issued else None,
        "log": {},
    }
    if fg is None or issued is None:
        return loc
    d = issued.date()
    for f in fg.findall("forecast"):
        te = f.find("temperatures/temperature")
        kind = te.get("class") if te is not None else None
        name = (f.find("period").get("textForecastName") if f.find("period") is not None else "") or ""
        if kind not in ("high", "low"):
            kind = "low" if "night" in name.lower() or name.lower() == "tonight" else "high"
        key = f"{d.isoformat()}|{'day' if kind == 'high' else 'night'}"
        text = (f.findtext("textSummary") or "").strip()
        short = (f.findtext("abbreviatedForecast/textSummary") or "").strip()
        e = {"cond": sky_text(text) or short, "kind": kind}
        tc = num(te.text if te is not None else None)
        if tc is not None:
            e["tempC"] = tc
        speeds = [num(w.findtext("speed")) for w in f.findall("winds/wind")]
        gusts = [num(w.findtext("gust")) for w in f.findall("winds/wind")]
        speeds = [s for s in speeds if s is not None]
        gusts = [g for g in gusts if g]
        if speeds:
            e["windKmh"] = max(speeds)
        if gusts:
            e["gustKmh"] = max(gusts)
        pt = [(p.text or "").strip().lower() for p in f.findall("precipitation/precipType") if (p.text or "").strip()]
        if pt:
            snowy = re.search(r"flurr|snow", short + " " + text, re.I)
            words = set()
            for x in pt:
                words |= {w.strip() for w in re.split(r"\band\b|,|/", x) if w.strip()}
            if len(words) > 1 or ("rain" in words and snowy):
                e["type"] = "mixed"
            else:
                e["type"] = next(iter(words))
        elif re.search(r"rain|shower|drizzle", text, re.I):
            e["type"] = "mixed" if re.search(r"flurr|snow", text, re.I) else "rain"
        elif re.search(r"flurr|snow", text, re.I):
            e["type"] = "snow"
        # forecast amounts: text "Amount 10 to 15 mm" first (gives the range), then XML accumulation
        lo = hi = None
        m = AMT.search(text)
        if m:
            lo, hi = float(m.group(1)), float(m.group(2) or m.group(1))
        else:
            for acc in f.findall("precipitation/accumulation"):
                a = acc.find("amount")
                if (acc.findtext("name") or "").strip().lower() in ("rain", "freezing rain") and a is not None \
                        and (a.get("units") or "mm").lower() == "mm" and num(a.text) is not None:
                    lo = hi = num(a.text)
        if hi is not None:
            e["mmMin"], e["mmMax"] = lo, hi
        sm = SNOW.search(text)
        if sm:  # snow kept separate: cm of snow is not mm of rain
            e["snowCmMax"] = float(sm.group(2) or sm.group(1))
        loc["log"][key] = e
        if kind == "low":
            d = d + timedelta(days=1)
    return loc

SITE_CODES = {'mississauga': 's0000786', 'toronto': 's0000458', 'oakville': 's0000367', 'ajax': 's0000710', 'newcastle': 's0000707', 'porthope': 's0000251', 'caledonia': 's0000548', 'haldimand': 's0000548', 'simcoe': 's0000424', 'tillsonburg': 's0000425', 'brantford': 's0000550', 'burlington': 's0000368', 'dundas': 's0000549', 'georgetown': 's0000789', 'pinegrove': 's0000424'}

CC_FALLBACK = {"simcoe": "tillsonburg", "pinegrove": "tillsonburg"}

def fetch_weather(prev):
    sites = site_list()
    out = {}
    for key, (place, names, lat, lon) in AREAS.items():
        try:
            s = next((x for x in sites if x.get("Codes") == SITE_CODES.get(key)), None) or pick_site(sites, names, lat, lon)
            code = s["Codes"]
            url = latest_file(code)
            if not url:
                raise RuntimeError(f"no recent file for {code}")
            loc = parse_city(get(url), place)
            loc["siteName"] = s.get("English Names")
            # keep past periods (last 5 days) from the previous run so 72 h rain and thaw checks work
            old = ((prev or {}).get("locations") or {}).get(key, {}).get("log", {})
            cutoff = (datetime.now(timezone.utc) - timedelta(days=5)).date().isoformat()
            merged = {k: v for k, v in old.items() if k[:10] >= cutoff and k not in loc["log"]}
            merged.update(loc["log"])
            loc["log"] = dict(sorted(merged.items()))
            out[key] = loc
            log("weather", key, "<-", s.get("English Names"), code, "periods", len(loc["log"]))
            mark("weather", key, f"{place} forecast ({s.get('English Names')}, {code})", True)
        except Exception as e:
            log("weather FAILED", key, repr(e))
            mark("weather", key, f"{place} forecast", False, e)
            if prev and key in (prev.get("locations") or {}):
                out[key] = prev["locations"][key]
    # Simcoe and Pine Grove forecast sites carry no current observations; weather.gc.ca shows
    # the Delhi station for them, which is the Tillsonburg site's observing station.
    for key, src in CC_FALLBACK.items():
        if key in out and src in out and not out[key].get("observed") and out[src].get("observed"):
            for f in ("station", "observed", "condition", "tempC", "pressureKpa", "tendency", "windDir", "windKmh", "gustKmh"):
                out[key][f] = out[src].get(f)
    return {"source": "Environment Canada (dd.weather.gc.ca city forecasts)",
            "updated": iso_utc(datetime.now(timezone.utc)), "locations": out}

# ---------------------------------------------------------------- flow
WO = ("https://wateroffice.ec.gc.ca/services/real_time_data/csv/inline?stations[]={sid}"
      "&parameters[]={par}&start_date={a}&end_date={b}")

def read_points(raw, value_cols):
    rd = csv.reader(io.StringIO(raw))
    hdr = [h.split("/")[0].strip().lower() for h in next(rd)]
    di = next(i for i, h in enumerate(hdr) if h.startswith("date"))
    vi = next(i for i, h in enumerate(hdr) if h in value_cols)
    pts = []
    for r in rd:
        if len(r) <= max(di, vi):
            continue
        v = num(r[vi])
        if v is None:
            continue
        try:
            t = datetime.fromisoformat(r[di].strip().replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        pts.append((t, v))
    pts.sort()
    return pts

def fetch_flow(prev):
    gauges = json.load(open(os.path.join(ROOT, "scripts", "gauges.json")))
    out = {}
    now = datetime.now(timezone.utc)
    a = (now - timedelta(hours=73)).strftime("%Y-%m-%d %H:%M:%S").replace(" ", "%20")
    b = (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S").replace(" ", "%20")
    for rid, g in gauges.items():
        src = ""
        try:
            pts = []
            # same source as the AI refresh: wateroffice real-time CSV (47 = discharge, 46 = level)
            try:
                par = 47 if g["kind"] == "discharge" else 46
                pts = read_points(get(WO.format(sid=g["id"], par=par, a=a, b=b)).decode("utf-8-sig"), ("value",))
                src = "wateroffice"
            except Exception as e:
                log("  wateroffice failed", rid, repr(e)[:120])
            if not pts:  # fallback: same Water Survey readings on the MSC Datamart
                col = "discharge" if g["kind"] == "discharge" else "water level"
                for f in ("daily", "hourly"):
                    try:
                        pts = read_points(get(f"{DD}/hydrometric/csv/ON/{f}/ON_{g['id']}_{f}_hydrometric.csv").decode("utf-8-sig"), (col,))
                        src = "datamart-" + f
                        break
                    except Exception as e:
                        log("  datamart failed", rid, f, repr(e)[:120])
            if not pts:
                raise RuntimeError("no readings")
            tl, vl = pts[-1]
            if now - tl > timedelta(hours=6):
                raise RuntimeError(f"last reading {tl.isoformat()} is over 6 h old")
            def near(hours):
                target = tl - timedelta(hours=hours)
                return min(pts, key=lambda p: abs((p[0] - target).total_seconds()))[1]
            w72 = [v for t, v in pts if t >= tl - timedelta(hours=72)]
            rec = {k: g[k] for k in ("id", "kind", "name") if k in g}
            if "base" in g:
                rec["base"], rec["baseYears"] = g["base"], g["baseYears"]
                if "baseDays" in g:
                    rec["baseDays"] = g["baseDays"]
            rec.update({"obs": tl.astimezone(timezone.utc).isoformat(), "v": vl, "v6": near(6), "v24": near(24),
                        "max72": max(w72), "min72": min(w72)})
            out[rid] = rec
            log("flow", rid, g["id"], src, vl, "at", rec["obs"])
            mark("flow", rid, f"{g.get('name', rid)} ({g['id']})", True, extra={"reading": rec["obs"]})
        except Exception as e:
            log("flow FAILED (kept previous)", rid, g["id"], repr(e)[:160])
            mark("flow", rid, f"{g.get('name', rid)} ({g['id']})", False, e)
            if prev and rid in (prev.get("rivers") or {}):
                out[rid] = prev["rivers"][rid]
    return {"source": "Water Survey of Canada real-time hydrometric data (provisional), via wateroffice.ec.gc.ca",
            "updated": iso_utc(now), "rivers": out}

# measured rain: nearest Environment Canada automatic station that reports hourly precipitation
# (Pearson and Hamilton airport report only manual observations without hourly amounts)
MEAS = {
    "toronto": ("6158355", "Toronto City"), "mississauga": ("6158355", "Toronto City"),
    "georgetown": ("6143092", "Guelph Turfgrass Institute"),
    "oakville": ("6153301", "Hamilton RBG"), "burlington": ("6153301", "Hamilton RBG"),
    "dundas": ("6153301", "Hamilton RBG"), "caledonia": ("6153301", "Hamilton RBG"),
    "haldimand": ("6153301", "Hamilton RBG"), "brantford": ("6140942", "Brantford Airport"),
    "simcoe": ("6131983", "Delhi"), "pinegrove": ("6131983", "Delhi"), "tillsonburg": ("6131983", "Delhi"),
    "ajax": ("6155875", "Oshawa Executive Airport"), "newcastle": ("6155875", "Oshawa Executive Airport"),
    "porthope": ("6151684", "Cobourg"),
}
SWOB = ("https://api.weather.gc.ca/collections/swob-realtime/items?f=json&limit=10000&msc_id-value={sid}"
        "&datetime={a}/{b}&properties=date_tm-value,pcpn_amt_pst1hr")

def measured_hours(sid, hours=97):
    """{UTC hour end (datetime): mm} from the station's hourly AUTO reports."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    url = SWOB.format(sid=sid, a=(now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      b=(now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    d = json.loads(get(url))
    out = {}
    for f in d.get("features", []):
        fid = str(f.get("id", ""))
        if "minute" in fid:
            continue
        p = f.get("properties", {})
        t = p.get("date_tm-value") or ""
        v = num(p.get("pcpn_amt_pst1hr"))
        if v is None or t[14:16] != "00":
            continue
        out[datetime.fromisoformat(t.replace("Z", "+00:00")).replace(microsecond=0)] = v
    return out

def rain_series(wx):
    """Hourly rain per area. Past hours: measured at the nearest automatic station.
    Later hours: forecast amounts (mm spread evenly over each 12 h period, day 6 AM to 6 PM,
    night 6 PM to 6 AM local; periods with no stated amount count as 0 mm).
    mm = what the page scores (measured, then forecast); fmm = forecast only, for comparison."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Toronto")
    cache, out = {}, {}
    now_l = datetime.now(tz).replace(tzinfo=None)
    for key, loc in (wx.get("locations") or {}).items():
        lg = loc.get("log") or {}
        if not lg:
            continue
        # forecast series, indexed by local hour start
        fc = {}
        for k, e in lg.items():
            ps = datetime.fromisoformat(k[:10]).replace(hour=6 if k.endswith("|day") else 18)
            for i in range(12):
                fc[ps + timedelta(hours=i)] = round((e.get("mmMax") or 0) / 12, 2)
        meas, sid, sname = {}, *MEAS.get(key, (None, None))
        if sid:
            try:
                if sid not in cache:
                    try:
                        cache[sid] = measured_hours(sid)
                        last = max(cache[sid]) if cache[sid] else None
                        if last is None:
                            raise RuntimeError("no hourly reports in the last 4 days")
                        mark("rain", sid, f"{sname} rain gauge ({sid})", True, extra={"reading": iso_utc(last)})
                    except Exception as e:
                        mark("rain", sid, f"{sname} rain gauge ({sid})", False, e)
                        raise
                for t_end, v in cache[sid].items():  # hour ending t_end (UTC) -> local hour start
                    meas[t_end.astimezone(tz).replace(tzinfo=None) - timedelta(hours=1)] = v
            except Exception as e:
                log("rain FAILED", key, sid, repr(e)[:160])
        start = min(list(fc) + list(meas) + [now_l.replace(minute=0, second=0, microsecond=0) - timedelta(hours=96)])
        start = max(start, now_l.replace(minute=0, second=0, microsecond=0) - timedelta(hours=96))
        end = max(list(fc) + list(meas)) + timedelta(hours=1)
        n = int((end - start).total_seconds() // 3600)
        last_meas = max(meas) if meas else None
        mm, fmm, src = [], [], []
        for i in range(n):
            h = start + timedelta(hours=i)
            f = fc.get(h, 0.0)
            fmm.append(f)
            if last_meas is not None and h <= last_meas:
                if h in meas:
                    mm.append(meas[h]); src.append("m")
                else:
                    mm.append(f); src.append("f")  # station gap: forecast fills in
            else:
                mm.append(f); src.append("f")
        rec = {"start": (start + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00"), "mm": mm, "fmm": fmm,
               "src": "".join(src), "station": sname,
               "measuredTo": (last_meas + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00") if last_meas else None}
        out[key] = rec
        log("rain", key, sname, "measured hours", src.count("m"))
    return {"source": "Measured: Environment Canada automatic stations (hourly SWOB reports). Forecast: Environment Canada forecast rain amounts.",
            "updated": wx.get("updated"), "locations": out}

def main():
    prev = {}
    if os.path.exists(OUT):
        try:
            prev = json.load(open(OUT))
        except Exception:
            prev = {}
    PREV_STATUS.update(prev.get("status") or {})
    wx = fetch_weather(prev.get("weather"))
    fl = fetch_flow(prev.get("flow"))
    ok_w, ok_f = len(wx["locations"]), len(fl["rivers"])
    data = {"generated": iso_utc(datetime.now(timezone.utc)), "weather": wx, "flow": fl,
            "rain": rain_series(wx)}
    data["status"] = STATUS
    data["log"] = log_lines[-60:]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    log(f"done: {ok_w}/{len(AREAS)} weather areas, {ok_f}/10 gauges")
    if ok_w == 0 and ok_f == 0:
        sys.exit(1)

if __name__ == "__main__":
    main()
