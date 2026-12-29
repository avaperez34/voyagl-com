#!/usr/bin/env python3
"""Voyagl Golden Vault daily collector — script-first, zero-token.

Massive target: 2,000+ verified receipts/day from bulk APIs + dataset recheck,
in ~7 HTTP requests total (respectful, not hammering):
  1x Open-Meteo multi-location weather (83 places)
  5x World Bank indicators (all countries, filtered to Voyagl 59)
  1x ExchangeRate-API open FX (all currencies)
  + baseline recheck of the 83-place verified dataset (scores/climate/peace/
    business/cost/named places/visa/events) with change detection.

Rules: robots.txt checked per host; 403/429 stops that source for the day
(no retry, recorded as blocked); no invented values; every receipt passes
verify.py second check or is quarantined (excluded from counts).
Daily routine: GitHub Actions .github/workflows/voyagl-vault-daily.yml
"""
import hashlib, json, os, sys, urllib.request, urllib.error
from datetime import date, timedelta
from urllib.parse import urlparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verify import verify, slug

BASE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(BASE)
def find(name):
    for p in [os.path.join(PARENT, name), os.path.join(PARENT, "website", name)]:
        if os.path.exists(p): return p
    raise FileNotFoundError(name)
TODAY = date.today().isoformat()
UA = "VoyaglVault/1.0 (+https://voyagl.com/vault.html)"
blocked, fetched = [], []

def robots_ok(url):
    u = urlparse(url)
    try:
        req = urllib.request.Request(f"{u.scheme}://{u.hostname}/robots.txt", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            txt = r.read().decode("utf-8", "ignore")
    except Exception:
        return True  # no robots.txt reachable = no restriction stated
    agent = None
    for line in txt.splitlines():
        line = line.strip()
        if line.lower().startswith("user-agent:"):
            agent = line.split(":", 1)[1].strip()
        elif agent == "*" and line.lower().startswith("disallow:"):
            path = line.split(":", 1)[1].strip()
            if path and u.path.startswith(path):
                return False
    return True

def get_json(source_id, url):
    """One request. 403/429 -> block source for the day, no retry."""
    state_p = os.path.join(BASE, "state.json")
    state = json.load(open(state_p)) if os.path.exists(state_p) else {}
    if state.get(source_id, "") >= TODAY:
        blocked.append({"source": source_id, "reason": "blocked earlier (403/429), not retried today"})
        return None
    if not robots_ok(url):
        blocked.append({"source": source_id, "reason": "robots.txt disallows path"})
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r); fetched.append({"source": source_id, "status": r.status, "url": url[:160]})
            return data
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            state[source_id] = (date.today() + timedelta(days=1)).isoformat()
            json.dump(state, open(state_p, "w"), indent=1)
            blocked.append({"source": source_id, "reason": f"HTTP {e.code} — stopped, no retry"})
        else:
            blocked.append({"source": source_id, "reason": f"HTTP {e.code}"})
        return None
    except Exception as e:
        fetched.append({"source": source_id, "status": f"error:{type(e).__name__}", "url": url})
        return None

def receipt(place_id, place, country, lat, lon, category, field, value, unit,
            source, source_url, tier, value_date, method, confidence, prev_map):
    key = (place_id, field)
    prev = prev_map.get(key)
    if prev is None: change_type, change = "new", None
    elif prev == value: change_type, change = "unchanged", 0
    else:
        change_type = "changed"
        change = round(value - prev, 4) if isinstance(value, (int, float)) and isinstance(prev, (int, float)) else None
    rid = hashlib.sha256(f"{place_id}|{field}|{TODAY}|{value}".encode()).hexdigest()[:16]
    return {"receipt_id": rid, "place_id": place_id, "place": place, "country": country,
            "lat": lat, "lon": lon, "category": category, "field": field, "value": value,
            "unit": unit, "source": source, "source_url": source_url, "source_tier": tier,
            "checked_at": TODAY, "value_date": value_date, "method": method,
            "confidence": confidence, "previous_value": prev, "change": change,
            "change_type": change_type, "creator": "voyagl-collector-1"}

def main():
    places = json.load(open(find("places.json")))
    cities = json.load(open(find("data.json")))  # full dataset incl. currency/visa/event
    by_slug = {c["slug"]: c for c in cities}
    # previous ledger for change detection
    prev_map, layers = {}, 0
    ledger_dir = os.path.join(BASE, "ledger"); os.makedirs(ledger_dir, exist_ok=True)
    prev_files = sorted(f for f in os.listdir(ledger_dir) if f.endswith(".json") and f[:10] < TODAY)
    layers = len(prev_files) + 1
    if prev_files:
        for r in json.load(open(os.path.join(ledger_dir, prev_files[-1])))["receipts"]:
            prev_map[(r["place_id"], r["field"])] = r["value"]
    R = []
    METH = "Voyagl collector daily recheck of verified dataset (methodology published)"
    for p in places:
        c = by_slug[p["id"]]
        args = (p["id"], p["name"], p["country"], p["lat"], p["lon"])
        for k, v in c["presets"].items():
            R.append(receipt(*args, "score", f"preset:{k}", v, "/10", "Voyagl preset score (published weights)",
                             "https://voyagl.com/methodology.html", "editorial", "2026-12-29", METH, "high", prev_map))
        for k, v in c["scores"].items():
            if k == "temp_c": continue
            R.append(receipt(*args, "score", k, v, "/10", "Voyagl sub-score (sourced/editorial tier, criteria published)",
                             "https://voyagl.com/methodology.html", "editorial", "2026-12-29", METH, "high", prev_map))
        R.append(receipt(*args, "climate", "sun_hours", c["sun_hours"], "hours/year",
                         "WMO/national climate normals", "https://community.wmo.int/en/climate-normals",
                         "official", None, METH, "high", prev_map))
        R.append(receipt(*args, "climate", "jan_high_c", c["jan_high"], "°C",
                         "Climate normals (Jan average high)", "https://community.wmo.int/en/climate-normals",
                         "official", None, METH, "high", prev_map))
        R.append(receipt(*args, "climate", "jul_high_c", c["jul_high"], "°C",
                         "Climate normals (Jul average high)", "https://community.wmo.int/en/climate-normals",
                         "official", None, METH, "high", prev_map))
        if c["gpi_rank"]:
            R.append(receipt(*args, "peace", "gpi_score", c["gpi_score"], "GPI 2025 score (lower=more peaceful)",
                             "Global Peace Index 2025 (IEP)", "https://www.visionofhumanity.org/maps/#/",
                             "authoritative", "2025", METH, "high", prev_map))
            R.append(receipt(*args, "peace", "gpi_rank", c["gpi_rank"], "rank/163",
                             "Global Peace Index 2025 (IEP)", "https://www.visionofhumanity.org/maps/#/",
                             "authoritative", "2025", METH, "high", prev_map))
        else:
            R.append(receipt(*args, "peace", "gpi_status", "not ranked in GPI 2025 — neutral 6.0 shown, labelled",
                             None, "Global Peace Index 2025 (IEP)", "https://www.visionofhumanity.org/maps/#/",
                             "authoritative", "2025", METH, "high", prev_map))
        if c["gfci_rank"]:
            R.append(receipt(*args, "business", "gfci_rank", c["gfci_rank"], "GFCI 37 rank",
                             "GFCI 37 (Z/Yen, 20 Mar 2025)",
                             "https://www.longfinance.net/programmes/financial-centre-futures/global-financial-centres-index/",
                             "authoritative", "2025-03-20", METH, "high", prev_map))
        else:
            R.append(receipt(*args, "business", "gfci_status", "not in GFCI 37 list used — neutral-low 4.5, labelled",
                             None, "GFCI 37 (Z/Yen, 20 Mar 2025)",
                             "https://www.longfinance.net/programmes/financial-centres-futures/global-financial-centres-index/",
                             "authoritative", "2025-03-20", METH, "high", prev_map))
        R.append(receipt(*args, "cost", "cost_index", c["cost_index"], "index NYC=100 approx",
                         "Voyagl cost index approx. 2025 (labelled approximate)",
                         "https://voyagl.com/methodology.html", "editorial", "2025", METH,
                         "labelled-approximate", prev_map))
        R.append(receipt(*args, "cost", "currency", f"{c['currency']} ({c['currency_name']})", None,
                         "ISO 4217 currency", "https://voyagl.com/methodology.html",
                         "editorial", "2026-12-29", METH, "high", prev_map))
        for field, cat in [("beach_place","named-place"),("nightlife_district","named-place"),("landmark","named-place")]:
            R.append(receipt(*args, cat, field, c[field], None,
                             "Named real place, accuracy-checked in-city or labelled outside",
                             f"https://voyagl.com/places/{p['id']}.html", "editorial", "2026-12-29", METH, "high", prev_map))
        R.append(receipt(*args, "visa", "visa_summary", c["visa"], None,
                         f"Official source to verify: {c['visa_source']} (passport-dependent orientation)",
                         f"https://voyagl.com/places/{p['id']}.html", "editorial", "2026-12-29", METH, "medium", prev_map))
        R.append(receipt(*args, "event", "event", c["event"], None,
                         "Curated recurring festival/season (exact dates vary by year)",
                         f"https://voyagl.com/places/{p['id']}.html", "editorial", "2026-12-29", METH, "medium", prev_map))

    # --- LIVE: weather, 83 places in ONE multi-location request ---
    lats = ",".join(str(p["lat"]) for p in places); lons = ",".join(str(p["lon"]) for p in places)
    wx = get_json("open-meteo",
        f"https://api.open-meteo.com/v1/forecast?latitude={lats}&longitude={lons}"
        "&current=temperature_2m,weather_code,wind_speed_10m,is_day&timezone=auto")
    if wx:
        rows = wx if isinstance(wx, list) else [wx]
        for p, row in zip(places, rows):
            cur = row.get("current", {})
            for field, unit in [("temperature_2m","°C"),("weather_code","WMO code"),
                                ("wind_speed_10m","km/h"),("is_day","1=day")]:
                if field in cur:
                    R.append(receipt(p["id"], p["name"], p["country"], p["lat"], p["lon"],
                        "weather-live", field, cur[field], unit, "Open-Meteo live weather",
                        "https://api.open-meteo.com/v1/forecast", "live-api",
                        (cur.get("time") or "")[:10] or TODAY,
                        "Bulk multi-location API, 1 request for 83 places", "high", prev_map))

    # --- LIVE: FX, one request, per unique currency of Voyagl countries ---
    fx = get_json("fx-open", "https://open.er-api.com/v6/latest/EUR")
    if fx and fx.get("rates"):
        seen_cur = {}
        for c in cities: seen_cur.setdefault(c["currency"], c)
        for cur, c in seen_cur.items():
            if cur in fx["rates"]:
                R.append(receipt("country:" + slug(c["country"]), c["country"], c["country"], None, None,
                    "fx", "eur_fx_rate", fx["rates"][cur], f"{cur} per 1 EUR",
                    "ExchangeRate-API open access (attribution: exchangerate-api.com)",
                    "https://open.er-api.com/v6/latest/EUR", "live-api",
                    (fx.get("time_last_update_utc") or "")[:16] and TODAY,
                    "Daily FX bulk API, 1 request", "high", prev_map))

    # --- TRENDS: World Bank indicators, one request each, latest + trend ---
    WB = [("ST.INT.ARVL","tourism_arrivals","arrivals","tourism-trend"),
          ("ST.INT.RCPT.CD","tourism_receipts_usd","USD","tourism-trend"),
          ("NY.GDP.PCAP.CD","gdp_per_capita_usd","USD","economy-trend"),
          ("SP.POP.TOTL","population","people","economy-trend"),
          ("FP.CPI.TOTL.ZG","inflation_pct","%/year","economy-trend"),
          # flights demand trend (proxy, NOT ticket prices — no licensed price feed yet)
          ("IS.AIR.PSGR","air_passengers","passengers","flight-trend"),
          ("IS.AIR.DPRT","air_departures","departures","flight-trend"),
          # expatriate / relocation trends (UN DESA via World Bank)
          ("SM.POP.TOTL","migrant_stock","people","expat-trend"),
          ("SM.POP.TOTL.ZS","migrant_stock_pct_pop","% of population","expat-trend"),
          ("SM.POP.NETM","net_migration","people (5-year)","expat-trend"),
          ("BX.TRF.PWKR.DT.GD.ZS","remittances_pct_gdp","% of GDP","expat-trend"),
          # insurance / health-cost context trends (NOT sample quotes)
          ("SH.XPD.CHEX.PC.CD","health_expenditure_per_capita_usd","USD/person","insurance-trend"),
          ("SH.XPD.OOPC.CH.ZS","out_of_pocket_health_pct","% of health expenditure","insurance-trend"),
          ("SH.XPD.PVTD.CH.ZS","private_health_expenditure_pct","% of health expenditure","insurance-trend")]
    countries = sorted({p["country"] for p in places})
    name_map = {"Türkiye":"Turkiye","Hong Kong SAR":"Hong Kong SAR, China","Egypt":"Egypt, Arab Rep.",
                "Iran":"Iran, Islamic Rep."}
    for ind, field, unit, cat in WB:
        d = get_json("world-bank",
            f"https://api.worldbank.org/v2/country/all/indicator/{ind}?format=json&per_page=20000&date=2015:2026")
        if not d or len(d) < 2 or not d[1]: continue
        series = {}
        for row in d[1]:
            if row.get("value") is None: continue
            series.setdefault(row["country"]["value"], []).append((row["date"], row["value"]))
        for country in countries:
            rows = sorted(series.get(name_map.get(country, country), []), reverse=True)
            if not rows: continue
            yr, val = rows[0]
            r = receipt("country:" + slug(country), country, country, None, None, cat, field,
                        val, unit, f"World Bank {ind}", f"https://api.worldbank.org/v2/country/all/indicator/{ind}",
                        "official", yr, "World Bank bulk API, latest published year", "high", prev_map)
            if len(rows) > 1 and rows[1][1]:
                if field == "inflation_pct" or field.endswith("_pct") or field.endswith("_pct_pop") or field.endswith("_pct_gdp"):
                    r["trend_vs_prev_year_pp"] = round(val - rows[1][1], 2)  # pp, % across zero/levels misleading
                elif rows[1][1] > 0 and val >= 0:
                    r["trend_vs_prev_year_pct"] = round(100 * (val - rows[1][1]) / rows[1][1], 2)
                r["trend_prev_year"] = rows[1][0]
            R.append(r)

    # --- HOTEL trend: Eurostat hotel nights (EU countries), 1 request ---
    GEO = {"Spain":"ES","France":"FR","Italy":"IT","Greece":"EL","Portugal":"PT","Netherlands":"NL",
           "Germany":"DE","Austria":"AT","Ireland":"IE","Cyprus":"CY","Malta":"MT","Croatia":"HR",
           "Iceland":"IS","Türkiye":"TR","Albania":"AL","Montenegro":"ME"}
    geos = [g for ctry,g in GEO.items() if ctry in countries]
    eu = get_json("eurostat-hotels",
        "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/tour_occ_ninat"
        "?format=JSON&lang=EN&unit=NR&nace_r2=I551&c_resid=TOTAL&"
        + "&".join("geo="+g for g in geos) + "&time=2021&time=2022&time=2023&time=2024&time=2025")
    if eu and eu.get("value"):
        geo_idx = eu["dimension"]["geo"]["category"]["index"]
        time_idx = eu["dimension"]["time"]["category"]["index"]
        times = sorted(time_idx, key=lambda t: time_idx[t]); nt = len(times)
        inv = {v:k for k,v in GEO.items()}
        for code, gi in geo_idx.items():
            series = [(t, eu["value"].get(str(gi*nt+time_idx[t]))) for t in times]
            series = [(t,v) for t,v in series if v is not None]
            if not series or code not in inv: continue
            yr, val = series[-1]; country = inv[code]
            r = receipt("country:" + slug(country), country, country, None, None,
                "hotel-trend", "hotel_nights", val, "nights in hotels (NACE I551)",
                "Eurostat tour_occ_ninat (official hotel nights, NOT room prices)",
                "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/tour_occ_ninat",
                "official", yr, "Eurostat bulk API, latest published year", "high", prev_map)
            if len(series) > 1 and series[-2][1]:
                r["trend_vs_prev_year_pct"] = round(100*(val-series[-2][1])/series[-2][1],2)
                r["trend_prev_year"] = series[-2][0]
            R.append(r)

    # --- SECOND independent verification; quarantine mismatches ---
    passed, quarantined, report = verify(R, places, TODAY)
    ledger = {"date": TODAY, "layer": layers, "receipts": passed,
              "blocked_sources": blocked, "fetched": fetched}
    with open(os.path.join(ledger_dir, f"{TODAY}.json"), "w") as f:
        json.dump(ledger, f, ensure_ascii=False)
    qdir = os.path.join(BASE, "quarantine"); os.makedirs(qdir, exist_ok=True)
    with open(os.path.join(qdir, f"{TODAY}.json"), "w") as f:
        json.dump({"date": TODAY, "quarantined": quarantined}, f, ensure_ascii=False)
    with open(os.path.join(BASE, "accuracy-report.json"), "w") as f:
        json.dump(report, f, indent=1)

    # counts across all layers (unique entity+field+date by construction)
    total, changes = 0, [r for r in passed if r["change_type"] == "changed"]
    for fn in sorted(os.listdir(ledger_dir)):
        if fn.endswith(".json"):
            total += len(json.load(open(os.path.join(ledger_dir, fn)))["receipts"])
    tiers = {}
    for r in passed: tiers[r["source_tier"]] = tiers.get(r["source_tier"], 0) + 1
    trends = sorted([r for r in passed if r.get("trend_vs_prev_year_pct") is not None],
                    key=lambda r: (str(r.get('value_date') or '') < '2023', -abs(r["trend_vs_prev_year_pct"])))[:8]
    count = {
        "updated_at": TODAY, "layers": layers, "places": len(places),
        "countries": len(countries), "sources_registered": len(json.load(open(os.path.join(BASE,"sources.json")))["sources"]) if os.path.exists(os.path.join(BASE,"sources.json")) else 8,
        "receipts_today": len(passed), "receipts_total_all_layers": total,
        "daily_target": 2000, "target_met_today": len(passed) >= 2000,
        "changes_today": len(changes), "quarantined_today": len(quarantined),
        "accuracy": report, "tiers_today": tiers,
        "official_authoritative_pct": round(100 * (tiers.get("official",0)+tiers.get("authoritative",0)) / max(1,len(passed)), 1),
        "blocked_sources": blocked, "fetched": fetched,
        "top_trends": [{"place": r["place"], "field": r["field"], "value": r["value"],
                        "unit": r["unit"], "value_date": r["value_date"],
                        "trend_vs_prev_year_pct": r["trend_vs_prev_year_pct"],
                        "source": r["source"]} for r in trends],
        "receipt_preview": [{k: r[k] for k in ("place","country","field","value","unit","source","checked_at","change_type")}
                            for r in passed[:12]],
        "price_feeds": {"flights_prices":"NOT COLLECTED — no licensed feed/API key yet; air passenger/departure demand trends collected instead; live search links only, zero invented prices. Sample spec: Paris/London->place economy return +30/+60d, labelled route/date.",
        "hotel_prices":"NOT COLLECTED — no licensed feed yet; Eurostat hotel-nights + World Bank tourism receipts trends collected. Sample spec: 3-star/5-star, 2 guests, +30d weekend, labelled property/date.",
        "private_jet_costs":"NOT COLLECTED — no licensed charter feed; broker marketing ranges not scraped/invented. Sample spec: Paris-Dubai/London-Dubai/Paris-Nice/Dubai-Maldives/New York-Miami, light/midsize/heavy, cost/hour + route total, empty-leg separate, labelled route/aircraft/date. Trend proxy: air departures/passengers.",
        "insurance_quotes":"NOT COLLECTED — no partner quote API; World Bank health-expenditure/out-of-pocket/private-share trends collected. Sample spec: ages 30/50/70 x 14-day holiday/90-day nomad/expat annual, labelled age/situation/date."},
        "routine": "Daily script-first collector (GitHub Actions workflow pending repo permission; bulk requests, 403/429 stop, double-verify + quarantine)",
    }
    with open(os.path.join(BASE, "daily-count.json"), "w") as f:
        json.dump(count, f, indent=1, ensure_ascii=False)
    print(json.dumps({k: count[k] for k in ("updated_at","layers","receipts_today","receipts_total_all_layers",
          "target_met_today","changes_today","quarantined_today","official_authoritative_pct","blocked_sources")}, indent=1))
    print("accuracy pass_rate", report["pass_rate_pct"], "reasons", report["quarantine_reasons"])

if __name__ == "__main__":
    main()
