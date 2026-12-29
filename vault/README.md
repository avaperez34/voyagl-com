# Voyagl Golden Vault
Verified travel trends/changes ledger for 83 places / 59 countries.
- `collect.py` — daily script-first collector (massive target 2,000+ receipts/day, ~7 bulk API requests)
- `verify.py` — second independent check (place/country/coords/source/date/range); mismatches quarantined
- `schema.json` / `sources.json` — receipt schema + source registry (official/weather/peace/business/events/FX/tourism)
- `ledger/YYYY-MM-DD.json` — one layer per day; `daily-count.json` — counts/trends/accuracy; `quarantine/` — rejected receipts with reasons
- Routine: GitHub Actions `voyagl-vault-daily` daily. Rules: robots respected, 403/429 stop no retry, no invented values, reviews never scraped/cached/resold, rankings never for sale.
- Lesson: Dubai/Abu Dhabi — every receipt re-checked against registry city/country/coords before counting.
