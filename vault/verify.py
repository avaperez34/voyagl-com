#!/usr/bin/env python3
"""Voyagl Golden Vault — SECOND independent verification pass.

Lesson (Dubai/Abu Dhabi, 2026-12-29): a receipt is only 'verified' after an
independent check of place / country / coordinates / source / date / value
range. Anything failing is QUARANTINED (excluded from ledger + counts),
never silently fixed or published.
"""
import json, math, os, re
from datetime import date
from urllib.parse import urlparse

# Country bounding boxes (lat_min, lat_max, lon_min, lon_max) — independent copy
BBOX = {
"United Arab Emirates":(22,27,51,57),"Qatar":(24,27,50,52),"Saudi Arabia":(16,33,34,56),
"Oman":(16,27,52,60),"Türkiye":(35,43,25,46),"Israel":(29,34,34,36),"Lebanon":(33,35,35,37),
"Greece":(34,42,19,30),"Portugal":(32,43,-32,-6),"Spain":(27,44,-19,5),"France":(41,52,-5,10),
"United Kingdom":(49,59,-8,2),"Italy":(35,47,6,19),"Netherlands":(50,54,3,8),"Germany":(47,55,5,16),
"Austria":(46,49,9,18),"Iceland":(63,67,-25,-11),"Ireland":(51,56,-11,-5),
"United States":(18,72,-172,-66),"Canada":(41,72,-142,-52),"Mexico":(14,33,-118,-86),
"Brazil":(-34,6,-74,-34),"Argentina":(-55,-21,-74,-53),"South Africa":(-35,-22,16,33),
"Morocco":(27,36,-11,-1),"Egypt":(22,32,24,37),"Kenya":(-5,6,33,42),"Tanzania":(-12,-1,29,41),
"India":(6,36,68,98),"Thailand":(5,21,97,106),"Singapore":(1,2,103,105),"Hong Kong SAR":(22,23,113,115),
"Japan":(24,46,122,146),"South Korea":(33,39,126,130),"Australia":(-44,-10,112,154),
"New Zealand":(-48,-33,166,179),"Indonesia":(-11,6,95,141),"Malaysia":(0,8,99,120),
"Maldives":(-1,8,72,74),"Seychelles":(-10,-4,55,56),"Mauritius":(-21,-19,57,58),
"Cyprus":(34,36,32,35),"Malta":(35,36,14,15),"Croatia":(42,47,13,20),"Montenegro":(41,44,18,21),
"Albania":(39,43,19,21),"Georgia":(41,44,39,47),"Sri Lanka":(5,10,79,82),"Fiji":(-19,-16,177,180),
"Cape Verde":(14,18,-26,-22),"Vietnam":(8,24,102,110),"Philippines":(4,19,116,127),
"Dominican Republic":(17,20,-72,-68),"Jamaica":(17,19,-79,-76),"Costa Rica":(8,12,-86,-82),
"Colombia":(-5,13,-79,-66),"Jordan":(29,34,34,40),"Peru":(-19,0,-82,-68),"Chile":(-56,-17,-76,-66),
}
# Named traps that must stay distinct (city != neighbour / island / landmark city)
TRAPS = [
    ("dubai", "abu-dhabi", "Dubai and Abu Dhabi are separate emirates/cities"),
    ("jakarta", "denpasar-bali", "Jakarta (Java) is not Bali (~1,000km east)"),
    ("stone-town-zanzibar", None, "Stone Town is not Nungwi (separate Zanzibar town)"),
    ("cairo", None, "Giza pyramids are in Giza, not Cairo"),
    ("cusco", None, "Machu Picchu is separate from Cusco city"),
    ("aqaba", None, "Petra is separate from Aqaba"),
]
ALLOW_HOSTS = {"api.open-meteo.com","api.worldbank.org","open.er-api.com","voyagl.com",
               "www.visionofhumanity.org","visionofhumanity.org","www.longfinance.net",
               "community.wmo.int","www.gov.uk","ec.europa.eu"}
RANGES = {  # field -> (min, max) for numeric values
    "sun_hours":(500,4500),"jan_high_c":(-30,45),"jul_high_c":(-10,55),
    "gpi_score":(1.0,3.6),"gpi_rank":(1,200),"gfci_rank":(1,150),
    "cost_index":(10,200),"temperature_2m":(-60,60),"wind_speed_10m":(0,250),
    "weather_code":(0,99),"eur_fx_rate":(0.00001,100000),
}
SCORE_FIELDS = {"climate","peace","beach","nightlife","culture","business","value"}

def slug(s): return re.sub(r"[^a-z0-9]+","-",s.lower()).strip("-")

def verify(receipts, places, today=None):
    """places: list from places.json. Returns (passed, quarantined, report)."""
    today = today or date.today().isoformat()
    reg = {p["id"]: p for p in places}
    countries = {p["country"] for p in places}
    passed, quarantined, seen = [], [], set()
    reasons = {}
    def fail(r, why):
        quarantined.append({**r, "quarantine_reason": why})
        reasons[why] = reasons.get(why, 0) + 1
    for r in receipts:
        pid, field = r.get("place_id"), r.get("field")
        # 1. identity: place or country-level entity must exist in registry
        is_country = pid == "country:" + slug(r.get("country",""))
        if pid not in reg and not is_country:
            fail(r, "unknown place_id"); continue
        if r.get("country") not in countries:
            fail(r, "unknown country"); continue
        # 2. city/country/coords match registry (the Dubai/Abu Dhabi check)
        if pid in reg:
            p = reg[pid]
            if r.get("place") != p["name"]:
                fail(r, f"place name mismatch registry ({r.get('place')} != {p['name']})"); continue
            if r.get("country") != p["country"]:
                fail(r, f"country mismatch registry ({r.get('country')} != {p['country']})"); continue
            if r.get("lat") is not None:
                if abs(r["lat"]-p["lat"]) > 1.5 or abs(r["lon"]-p["lon"]) > 1.5:
                    fail(r, "coords >1.5deg from registry place"); continue
                bb = BBOX.get(p["country"])
                if bb and not (bb[0] <= r["lat"] <= bb[1] and bb[2] <= r["lon"] <= bb[3]):
                    fail(r, "coords outside country bbox"); continue
        # 3. source allowlist + date sanity
        host = urlparse(r.get("source_url","")).hostname or ""
        if host not in ALLOW_HOSTS:
            fail(r, f"source host not allowlisted ({host})"); continue
        ca = r.get("checked_at","")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", ca or "") or ca > today:
            fail(r, "checked_at invalid/future"); continue
        vd = r.get("value_date")
        if vd and not re.fullmatch(r"\d{4}(-\d{2}-\d{2})?", vd):
            fail(r, "value_date invalid"); continue
        # 4. value ranges
        v = r.get("value")
        if field in RANGES and isinstance(v,(int,float)):
            lo,hi = RANGES[field]
            if not (lo <= v <= hi):
                fail(r, f"value out of range {field}={v}"); continue
        if (field in SCORE_FIELDS or field.startswith("preset:")) and isinstance(v,(int,float)):
            if not (0 <= v <= 10):
                fail(r, f"score out of range {field}={v}"); continue
        if v is None or v == "":
            fail(r, "empty value (never invent)"); continue
        # 5. duplicate entity+field+checked_at
        key = (pid, field, ca)
        if key in seen:
            fail(r, "duplicate entity+field+date"); continue
        seen.add(key)
        passed.append(r)
    # 6. trap distinctness on registry itself
    trap_checks = []
    for a, b, note in TRAPS:
        ok = a in reg and (b is None or (b in reg and reg[a]["lat"] != reg[b]["lat"]))
        trap_checks.append({"trap": note, "ok": bool(ok)})
    report = {
        "checked_at": today, "receipts_checked": len(receipts),
        "passed": len(passed), "quarantined": len(quarantined),
        "pass_rate_pct": round(100*len(passed)/len(receipts),2) if receipts else 0,
        "quarantine_reasons": reasons, "trap_checks": trap_checks,
        "registry_places": len(reg), "registry_countries": len(countries),
        "lesson": "Dubai/Abu Dhabi: city, country and coords are re-checked independently for every receipt; mismatches are quarantined, not corrected silently.",
    }
    return passed, quarantined, report

if __name__ == "__main__":
    import sys
    base = os.path.dirname(os.path.abspath(__file__))
    places = json.load(open(os.path.join(base, "..", "places.json")))
    ledger = json.load(open(sys.argv[1]))
    p, q, rep = verify(ledger["receipts"], places)
    print(json.dumps(rep, indent=1))
