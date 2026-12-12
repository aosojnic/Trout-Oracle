# Trout Oracle

Fishing conditions planner for southern Ontario trout and steelhead streams.

- `docs/index.html`: the page (served by GitHub Pages).
- `scripts/fetch.py`: pulls Environment Canada city forecasts and observations (15 areas) and Water Survey of Canada real-time gauges (10 rivers) from dd.weather.gc.ca, and writes `docs/data.json`. Standard library only, no AI.
- `.github/workflows/refresh.yml`: runs the script every hour and publishes the page.

Manual refresh: Actions tab, "Refresh fishing data", Run workflow.
- `docs/sources.pdf`: every input and where it comes from. Rebuild after changing rules or sources: `pip install reportlab && python3 scripts/make_sources_pdf.py`.
- `RULES.md`: each scoring rule, its source, and whether it is sourced or judgment.
