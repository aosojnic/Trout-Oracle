#!/usr/bin/env python3
"""Builds docs/sources.pdf: every input Trout Oracle uses and where it comes from.
Reads docs/index.html, docs/data.json, scripts/gauges.json, scripts/fetch.py and RULES.md.
Run: python3 scripts/make_sources_pdf.py   (needs reportlab)"""
import json, os, re, html
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
page = open(os.path.join(ROOT, "docs/index.html"), encoding="utf-8").read()
data = json.load(open(os.path.join(ROOT, "docs/data.json")))
gauges = json.load(open(os.path.join(ROOT, "scripts/gauges.json")))
fetch = open(os.path.join(ROOT, "scripts/fetch.py")).read()
rules = open(os.path.join(ROOT, "RULES.md"), encoding="utf-8").read()

ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=20, spaceAfter=4)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13.5, spaceBefore=12, spaceAfter=4, textColor=colors.HexColor("#22403b"))
B = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=12.5)
C = ParagraphStyle("c", parent=B, fontSize=8.3, leading=10.4)
CH = ParagraphStyle("ch", parent=C, fontName="Helvetica-Bold")
LINK = '<link href="{u}" color="#1f5f8b"><u>{t}</u></link>'

def md(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`(.+?)`", r"\1", s)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", lambda m: LINK.format(u=m.group(2), t=m.group(1)), s)

def table(head, rows, widths):
    t = Table([[Paragraph(h, CH) for h in head]] + [[Paragraph(c, C) for c in r] for r in rows], colWidths=[w * inch for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6eeec")), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c8d3d0")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    return t

S = []
S.append(Paragraph("Trout Oracle: sources and references", H1))
S.append(Paragraph(f"Every input the page uses and where it comes from. Built from the live code and data file on {data.get('generated','')[:10]} (UTC). "
                   "Live data is pulled every hour by a script with no AI. Regulations and scoring rules are built into the page and were checked by hand.", B))

# ---- 1 live weather
names = dict(re.findall(r"\{id:'(\w+)',n:'([^']+)'", page))
wxmap = dict(re.findall(r"(\w+):'(\w+)'", re.search(r"const WXMAP=\{([^}]*)\}", page).group(1)))
areas = {}
for k, v in (data.get("status", {}).get("weather") or {}).items():
    areas[k] = v["name"]
for k, loc in (data.get("weather", {}).get("locations") or {}).items():
    areas.setdefault(k, loc.get("place", k))
rows = []
for k, nm in areas.items():
    rv = sorted({names.get(r, r) for r, a in wxmap.items() if a == k})
    obs = (data["weather"]["locations"].get(k) or {}).get("station") or ""
    rows.append([html.escape(nm), html.escape(obs), html.escape(", ".join(rv)) or "Not used for a river (kept for other areas)"])
S.append(Paragraph("1. Weather forecasts and current conditions (pulled hourly)", H2))
S.append(Paragraph("Source: Environment and Climate Change Canada city forecasts, " + LINK.format(u="https://dd.weather.gc.ca/today/citypage_weather/", t="dd.weather.gc.ca citypage_weather") +
                   ". Gives sky, temperature highs and lows, wind and gusts, rain and snow amounts and current pressure. Used for: conditions, wind, overnight frost, snowmelt, air-temperature trend, rain forecast, thaw trigger.", B))
S.append(table(["Area and forecast site (code)", "Current-conditions station", "Rivers that use it"], rows, [2.6, 1.7, 3.0]))
S.append(Paragraph("Section overrides: the Credit above Hwy 407 uses Georgetown, and the Grand from Paris to Brantford uses Brantford.", C))

# ---- 2 gauges
S.append(Paragraph("2. River flow (pulled hourly)", H2))
S.append(Paragraph("Source: Water Survey of Canada real-time hydrometric data (provisional), " + LINK.format(u="https://wateroffice.ec.gc.ca/", t="wateroffice.ec.gc.ca") +
                   ", with the MSC Datamart copy as a backup. Each reading is compared with that month's daily flows for the years shown to class flow as high, rising, dropping, normal or low.", B))
rows = []
for rid, g in gauges.items():
    rows.append([html.escape(names.get(rid, rid)), g["id"], html.escape(g.get("name", "")), g["kind"], g.get("baseYears", "level only: no percentiles")])
S.append(table(["River", "Station", "Gauge", "Reading", "Monthly comparison years"], rows, [1.7, 0.8, 2.3, 0.8, 1.7]))

# ---- 3 rain
S.append(Paragraph("3. Measured rain (pulled hourly)", H2))
S.append(Paragraph("Source: Environment and Climate Change Canada automatic weather stations, hourly SWOB reports, " + LINK.format(u="https://api.weather.gc.ca/collections/swob-realtime", t="api.weather.gc.ca swob-realtime") +
                   ". Past hours use the measured amount; future hours use the forecast amount. Used for 24 h and 72 h rain, the flow estimate when no gauge reading applies, and the fresh-fish trigger.", B))
meas = re.findall(r'"(\w+)": \("(\d+)", "([^"]+)"\)', re.search(r"MEAS = \{(.*?)\n\}", fetch, re.S).group(1))
st = {}
for area, sid, sname in meas:
    st.setdefault((sid, sname), []).append(area)
place = dict(re.findall(r'"(\w+)": \("([^"]+)", \[', fetch))
rows = [[html.escape(sname), sid, html.escape(", ".join(sorted(place.get(x, x) for x in a)))] for (sid, sname), a in st.items()]
S.append(table(["Station", "Climate ID", "Forecast areas it measures for"], rows, [2.2, 1.0, 4.1]))

# ---- 4 typed inputs
S.append(Paragraph("4. Inputs you enter", H2))
S.append(Paragraph("Water temperature, temperature trend, visibility, and any flow, sky or wind override come from you. Nothing is pulled for these. "
                   "Credit Valley Conservation water sensors are not pulled.", B))

# ---- 5 regulations
S.append(Paragraph("5. Regulations and seasons", H2))
zu = sorted(set(re.findall(r"https?://(?:www\.)?ontario\.ca/document/ontario-fishing-regulations-summary/[\w-]+", page)))
S.append(Paragraph("Source: 2026 Ontario Fishing Regulations Summary (Ontario Ministry of Natural Resources). " +
                   "; ".join(LINK.format(u=u, t=u.rsplit('/', 1)[-1].replace('-', ' ').title()) for u in zu) +
                   ". Seasons, limits, sanctuaries, lure-only sections and the 23 m rule below dams come from these pages. Dates after 2026 show as unverified until the 2027 summary is checked.", B))

# ---- 6 rules from RULES.md
S.append(Paragraph("6. Scoring rules and their sources", H2))
S.append(Paragraph("Each rule that turns inputs into scores, rankings and advice. Sourced = matches a government, peer-reviewed or recognized expert source. Judgment = no source sets the number.", B))
for block in re.split(r"\n## ", rules)[1:]:
    title, *lines = block.split("\n")
    if title.startswith("Regulations"):
        continue
    tl = [l for l in lines if l.startswith("|")]
    if len(tl) < 3:
        continue
    head = [md(c.strip()) for c in tl[0].strip("|").split("|")]
    body = [[md(c.strip()) for c in l.strip("|").split("|")] for l in tl[2:]]
    w = {2: [3.6, 3.7], 3: [2.6, 1.6, 3.1]}.get(len(head), [7.3 / len(head)] * len(head))
    S.append(KeepTogether([Paragraph("<b>" + html.escape(title) + "</b>", B), Spacer(1, 3)]))
    S.append(table(head, body, w)); S.append(Spacer(1, 6))

# ---- 7 every other reference in the page
S.append(Paragraph("7. Spots, fish profiles, presentation and tackle references", H2))
S.append(Paragraph("Every other source linked in the page: public access spots, fish profiles, presentation, tackle and method notes.", B))
refs = {}
for t, u in re.findall(r"\['([^'\]]{3,90})','(https?://[^']+)'\]", page):
    refs.setdefault(u, html.unescape(t))
for u, t in re.findall(r'<a href="(https?://[^"]+)"[^>]*>([^<]{2,120})</a>', page):
    refs.setdefault(u, html.unescape(t))
for u in re.findall(r"https?://[\w./%?=&#-]+", rules):
    refs.setdefault(u.rstrip(').'), "")
skip = ("google.com/maps", "fonts.g", "claude.ai")
rows = []
for u, t in sorted(refs.items(), key=lambda x: (re.sub(r"^https?://(www\.)?", "", x[0]))):
    if any(s in u for s in skip) or "ontario-fishing-regulations-summary" in u:
        continue
    host = re.sub(r"^https?://(www\.)?", "", u).split("/")[0]
    rows.append([html.escape(t or host), LINK.format(u=html.escape(u), t=html.escape(u if len(u) < 95 else u[:92] + "..."))])
S.append(table(["Reference", "Link"], rows, [2.3, 5.0]))

def foot(c, d):
    c.saveState(); c.setFont("Helvetica", 7.5); c.setFillColor(colors.grey)
    c.drawString(0.6 * inch, 0.45 * inch, "Trout Oracle · sources and references"); c.drawRightString(7.9 * inch, 0.45 * inch, f"Page {d.page}"); c.restoreState()
doc = SimpleDocTemplate(os.path.join(ROOT, "docs/sources.pdf"), pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch, topMargin=0.6 * inch, bottomMargin=0.7 * inch,
                        title="Trout Oracle: sources and references", author="Trout Oracle")
doc.build(S, onFirstPage=foot, onLaterPages=foot)
print("wrote docs/sources.pdf,", len(rows), "references")
