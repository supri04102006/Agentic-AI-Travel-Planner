import os
from datetime import date, timedelta
from itertools import permutations
from math import dist, radians, sin, cos, asin, sqrt, ceil
import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

load_dotenv()
GOOGLE_KEY = os.getenv("GOOGLE_KEY", "")   # put the key in .env file
MIN_KM, SPREAD_KM = 5, 30
# Rs per person: (saver, comfort). Stay is per night, others per day.
RATE = {"Stay": (400, 800), "Food": (300, 600), "Local travel": (150, 300), "Entry tickets": (50, 200)}
INSIDE = {"museum", "art_gallery", "shopping_mall", "aquarium", "movie_theater", "bowling_alley", "planetarium"}
FEES = {"aquarium": 300, "amusement_park": 600, "zoo": 150, "planetarium": 100, "museum": 100,
        "art_gallery": 50, "movie_theater": 250, "bowling_alley": 300, "park": 50,
        "hindu_temple": 0, "church": 0, "mosque": 0, "place_of_worship": 0, "shopping_mall": 0, "beach": 0}
app = FastAPI()

class Trip(BaseModel):
    destination: str
    start: date
    end: date
    members: int
    budget: int
    interests: list[str]
    lat: float | None = None
    lng: float | None = None
    demo_rain: bool = False          # used only by the Evaluation page
    exclude: list[str] = []
    only: int | None = None          # revise only this day
    level: str | None = None         # "Comfort" or "Saver" for that day
    keep: list[str] = []             # places used by other days

@app.get("/")
def home(): return FileResponse("index.html")
@app.get("/style.css")
def css(): return FileResponse("style.css")
@app.get("/script.js")
def js(): return FileResponse("script.js")

def days_of(t):
    n = (t.end - t.start).days + 1
    if not 1 <= n <= 7 or t.members < 1:
        raise HTTPException(400, "Trip must be 1 to 7 days with at least 1 member")
    return n

@app.post("/api/budget")
def budget(t: Trip):
    n = days_of(t)
    units = {k: t.members * (n - 1 if k == "Stay" else n) for k in RATE}
    low = sum(RATE[k][0] * units[k] for k in RATE)
    high = sum(RATE[k][1] * units[k] for k in RATE)
    share = max(0, min(1, (t.budget - low) / max(1, high - low)))
    return {"ok": t.budget >= low, "budget": t.budget, "minimum": low, "share": share}

def google(url, body, mask):
    if not GOOGLE_KEY:
        raise HTTPException(500, "GOOGLE_KEY missing in .env file")
    r = requests.post(url, json=body, timeout=30,
                      headers={"X-Goog-Api-Key": GOOGLE_KEY, "X-Goog-FieldMask": mask})
    if not r.ok:
        raise HTTPException(502, "Google API error: " + r.json().get("error", {}).get("message", r.text))
    return r.json()

def search(query, box=None):
    body = {"textQuery": query}
    if box: body["locationRestriction"] = {"rectangle": box}
    mask = "places.id,places.displayName,places.location,places.formattedAddress,places.types,places.viewport,places.rating"
    return google("https://places.googleapis.com/v1/places:searchText", body, mask).get("places", [])

def xy(p): return (p["location"]["latitude"], p["location"]["longitude"])

def km_between(a, b):
    la1, lo1, la2, lo2 = map(radians, (*a, *b))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * asin(sqrt(h))

def widen(box, km=SPREAD_KM):
    d = km / 111
    lo, hi = box["low"], box["high"]
    return {"low": {"latitude": lo["latitude"] - d, "longitude": lo["longitude"] - d},
            "high": {"latitude": hi["latitude"] + d, "longitude": hi["longitude"] + d}}

def spread_picks(free, count=3):
    picks = []
    for p in free:
        if all(km_between(xy(p), xy(q)) >= MIN_KM for q in picks):
            picks.append(p)
        if len(picks) == count: return picks
    rest = [p for p in free if p not in picks]
    while rest and len(picks) < count:
        best = max(rest, key=lambda p: min([km_between(xy(p), xy(q)) for q in picks] or [0]))
        picks.append(best); rest.remove(best)
    return picks

# ---------- WEATHER (Open-Meteo, no API key needed) ----------
def meteo(url, lat, lng, fields, **extra):
    r = requests.get(url, timeout=30, params={"latitude": lat, "longitude": lng,
                     "timezone": "auto", "daily": fields, **extra})
    r.raise_for_status()
    d = r.json()["daily"]
    return [{k: d[k][i] for k in d} for i in range(len(d["time"]))]

def same_day(d, year):
    try: return d.replace(year=year)
    except ValueError: return d.replace(year=year, day=28)

def verdict(temp, rain, wind, chance):
    if rain >= 15 or (chance >= 60 and rain >= 7): return "Heavy rain likely"
    if temp >= 40: return "Very hot day"
    if wind >= 60: return "Strong winds"
    return ""

def report(source, temp, rain, wind, chance):
    why = verdict(temp, rain, wind, chance)
    sky = why or ("Light rain possible" if chance >= 40 else "No significant rain indicated")
    return {"headline": sky, "bad": bool(why), "source": source,
            "text": f"Maximum {temp:.1f}°C, rain chance {chance:.0f}%, rainfall {rain:.1f} mm, wind {wind:.0f} km/h"}

def weather(lat, lng, dates):
    out, base = {}, "temperature_2m_max,precipitation_sum,wind_gusts_10m_max"
    try:  # real forecast: next 16 days
        rows = meteo("https://api.open-meteo.com/v1/forecast", lat, lng,
                     base + ",precipitation_probability_max", forecast_days=16)
        for x in rows:
            d = date.fromisoformat(x["time"])
            if d in dates and x["temperature_2m_max"] is not None:
                out[d] = report("Live weather forecast", x["temperature_2m_max"], x["precipitation_sum"] or 0,
                                x["wind_gusts_10m_max"] or 0, x["precipitation_probability_max"] or 0)
    except requests.RequestException:
        pass
    far = [d for d in dates if d not in out]
    if not far: return out
    # far dates: study the same week in the last 5 years
    samples = {d: [] for d in far}
    year, found = far[0].year - 1, 0
    while found < 5 and year > far[0].year - 9:
        first = same_day(far[0], year) - timedelta(3)
        last = first + (far[-1] - far[0]) + timedelta(6)
        year -= 1
        if last > date.today() - timedelta(7): continue
        try:
            rows = meteo("https://archive-api.open-meteo.com/v1/archive", lat, lng, base,
                         start_date=str(first), end_date=str(last))
        except requests.RequestException:
            continue
        found += 1
        for d in far:
            mid = same_day(far[0], year + 1) + (d - far[0])
            samples[d] += [x for x in rows if x["temperature_2m_max"] is not None
                           and abs((date.fromisoformat(x["time"]) - mid).days) <= 3]
    for d, s in samples.items():
        if not s: continue
        avg = lambda k: sum(x[k] or 0 for x in s) / len(s)
        chance = 100 * sum((x["precipitation_sum"] or 0) >= 2.5 for x in s) / len(s)
        out[d] = report(f"Season estimate from past {found} years", avg("temperature_2m_max"),
                        avg("precipitation_sum"), avg("wind_gusts_10m_max"), chance)
    return out

def road_legs(points):
    def wp(p):
        return {"placeId": p["id"]} if "id" in p else {"location": {"latLng": p["location"]}}
    body = {"origin": wp(points[0]), "destination": wp(points[-1]),
            "intermediates": [wp(p) for p in points[1:-1]], "travelMode": "DRIVE"}
    res = google("https://routes.googleapis.com/directions/v2:computeRoutes", body,
                 "routes.legs.distanceMeters,routes.legs.duration")
    if not res.get("routes"): return []
    return [(round(l.get("distanceMeters", 0) / 1000, 1), round(int(l.get("duration", "0s")[:-1]) / 60))
            for l in res["routes"][0]["legs"]]

def day_cost(t, i, n, d, places, km):
    share = {"Comfort": 1, "Saver": 0}.get(t.level, budget(t)["share"])
    rate = {k: a + (b - a) * share for k, (a, b) in RATE.items()}
    weekend = d.weekday() >= 4
    fee = sum(next((FEES[x] for x in p.get("types", []) if x in FEES), 100) for p in places)
    split = {"Food": rate["Food"] * t.members * (1.1 if weekend else 1),
             "Transport": max(rate["Local travel"] * t.members, km * 18 * ceil(t.members / 4)),
             "Hotel": rate["Stay"] * t.members * (1.2 if weekend else 1) if i < n - 1 else 0,
             "Attractions": fee * t.members}
    split = {k: int(v) for k, v in split.items()}
    plan_type = "Comfort" if share >= 0.99 else "Saver" if share <= 0.01 else "Balanced"
    return {"type": plan_type, "split": split, "total": sum(split.values())}

def info(p):
    return {"name": p["displayName"]["text"], "id": p["id"], "lat": xy(p)[0], "lng": xy(p)[1],
            "address": p.get("formattedAddress", ""), "indoor": bool(INSIDE & set(p.get("types", [])))}

@app.post("/api/plan")
def plan(t: Trip):
    n = days_of(t)
    if not budget(t)["ok"]: raise HTTPException(400, "Please increase your budget")
    found = search(t.destination)
    if not found: raise HTTPException(404, "Destination not found")
    city = found[0]
    box, centre = city.get("viewport"), xy(city)
    if not box: raise HTTPException(400, "Enter a city or district name")
    box = widen(box)

    def pool(queries):
        seen = {}
        for q in queries:
            for p in search(f"{q} in {t.destination}", box):
                if p["id"] != city["id"]: seen.setdefault(p["id"], p)
        return list(seen.values())

    outdoor = pool([f"top {i} places" for i in t.interests])
    indoor = [p for p in pool(["museums", "shopping malls", "aquarium or planetarium"])
              if INSIDE & set(p.get("types", []))]
    dates = [t.start + timedelta(i) for i in range(n)]
    forecast = weather(*centre, dates)
    unknown = {"headline": "Weather not available", "text": "Try again later", "source": "-", "bad": False}
    sky = [dict(forecast.get(d, unknown)) for d in dates]
    if t.demo_rain:
        sky[min(1, n - 1)].update(headline="Heavy rain likely", bad=True)

    live = None
    if t.lat is not None and dist((t.lat, t.lng), centre) < 0.5:
        live = {"location": {"latitude": t.lat, "longitude": t.lng}}

    todo = [t.only] if t.only is not None else sorted(range(n), key=lambda i: not sky[i]["bad"])
    used, days = set(t.keep), [None] * n
    for i in todo:
        free = [p for p in (indoor if sky[i]["bad"] else outdoor) if p["id"] not in used]
        fresh = [p for p in free if p["id"] not in t.exclude]
        if len(fresh) < 3: fresh += [p for p in free if p["id"] in t.exclude]
        picks = spread_picks(fresh) if fresh else []
        used.update(p["id"] for p in picks)
        start = [live] if live else []
        def length(order):
            pts = [xy(p) for p in start + list(order)]
            return sum(dist(a, b) for a, b in zip(pts, pts[1:]))
        route = list(min(permutations(picks), key=length))
        points = start + route
        legs = road_legs(points) if len(points) > 1 else []
        if not live: legs = [None] + legs
        stops = []
        for j, p in enumerate(route):
            leg = legs[j] if j < len(legs) else None
            stops.append({**info(p), "km": leg[0] if leg else None, "min": leg[1] if leg else None})
        cost = day_cost(t, i, n, dates[i], route, sum(s["km"] or 0 for s in stops))
        days[i] = {"index": i, "date": str(dates[i]), **sky[i], "stops": stops, "cost": cost}

    # alternative indoor places for every day
    for d in filter(None, days):
        spare = [p for p in indoor if p["id"] not in used]
        d["alternatives"] = [info(p) for p in spare[:3]]
        used.update(p["id"] for p in spare[:3] if len(indoor) > 3 * n + 3)

    hotels = [] if t.only is not None else [
        {"name": h["displayName"]["text"], "address": h.get("formattedAddress", ""), "rating": h.get("rating")}
        for h in search(f"hotels in {t.destination}", box)[:4]]
    return {"city": city["displayName"]["text"], "resolved": city.get("formattedAddress", ""),
            "live": bool(live), "days": [d for d in days if d], "hotels": hotels}

@app.get("/api/evaluate")
def evaluate():
    cases = [("Mysuru, comfort budget", "Mysuru", 20000, False), ("Goa, saver budget with rain", "Goa", 5000, True),
             ("Goa, very low budget", "Goa", 1000, False)]
    rows = []
    for name, place, money, rain in cases:
        t = Trip(destination=place, start=date.today() + timedelta(1), end=date.today() + timedelta(2),
                 members=2, budget=money, interests=["Nature", "History"], demo_rain=rain)
        m = budget(t)
        if money == 1000:
            checks = {"Low budget rejected": not m["ok"]}
        else:
            try:
                days = plan(t)["days"]
                stops = [s for d in days for s in d["stops"]]
                checks = {"3 places every day": all(len(d["stops"]) == 3 for d in days),
                          "No repeated places": len(stops) == len({s["id"] for s in stops}),
                          "Places 5 km apart": all(km_between((a["lat"], a["lng"]), (b["lat"], b["lng"])) >= MIN_KM
                              for d in days for k, a in enumerate(d["stops"]) for b in d["stops"][k + 1:]),
                          "Daily cost calculated": all(d["cost"]["total"] > 0 for d in days)}
                bad = [s for d in days if d["bad"] for s in d["stops"]]
                if rain: checks["Indoor places on bad days"] = bool(bad) and all(s["indoor"] for s in bad)
            except Exception as e:
                checks = {"Plan generated (" + str(getattr(e, "detail", e)) + ")": False}
        rows.append({"name": name, "checks": checks})
    return rows