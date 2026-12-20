import hashlib
import json
import math
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
LABELS = ["Go", "Caution", "Wait", "Avoid"]

# Fog limits in metres: below 1st = Avoid, below 2nd = Wait, below 3rd = Caution
FOG_LIMITS = {
    "car": (200, 500, 1000),
    "bike": (500, 1000, 2000),
    "truck": (300, 700, 1000),
}

# Fog limits for people on foot, in metres. They follow the IMD fog categories
# (very dense under 50 m, dense under 200 m, moderate under 500 m). A design choice, not an official rule.
WALK_FOG_LIMITS = (50, 200, 500)

# US AQI limits: up to 1st = Go, up to 2nd = Caution, up to 3rd = Wait, above = Avoid
# Sensitive mode (children, elderly, asthma) uses stricter limits.
AIR_LIMITS = {False: (100, 150, 200), True: (50, 100, 150)}

SPEED_KMH = {"car": 60, "bike": 40, "truck": 45}   # assumed average speeds
ROAD_FACTOR = 1.25                                  # roads are longer than a straight line
MAX_ROAD_KM = 600
MAX_DAYS = 7                                        # plan up to 7 days ahead (air data covers ~7 days)
N_POINTS = 6                                        # check points along the route

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DISCLAIMER = ("Model-based forecast advisory, not an official warning. "
              "Check IMD and CPCB/SAFAR before travelling.")


# ---------- small helpers ----------

def get_json(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())


def respond(code, body):
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        "body": json.dumps(body) if body is not None else "",
    }


def clean(text, limit=60):
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def day_offset(date_str):
    """Days from today (IST) to a YYYY-MM-DD date. Raises ValueError if invalid or out of range."""
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Please choose a valid date.")
    offset = (d - datetime.now(IST).date()).days
    if offset < 0 or offset > MAX_DAYS:
        raise ValueError(f"Choose a date within the next {MAX_DAYS} days.")
    return offset


def fog_rank(v, vehicle):
    return rank_fog(v, FOG_LIMITS[vehicle])


def rank_fog(v, limits):
    if v is None:
        return 0
    avoid, wait, caution = limits
    if v < avoid:
        return 3
    if v < wait:
        return 2
    if v < caution:
        return 1
    return 0


def air_rank(aqi, sensitive):
    if aqi is None:
        return 0
    go, caution, wait = AIR_LIMITS[sensitive]
    if aqi <= go:
        return 0
    if aqi <= caution:
        return 1
    if aqi <= wait:
        return 2
    return 3


def geocode(name):
    data = get_json(
        "https://geocoding-api.open-meteo.com/v1/search?count=1&countryCode=IN&name="
        + urllib.parse.quote(name)
    )
    results = data.get("results")
    if not results:
        raise ValueError("Place not found in India: " + name)
    r = results[0]
    return {"name": r["name"], "lat": r["latitude"], "lon": r["longitude"]}


def haversine_km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp = p2 - p1
    dl = math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def fetch_grids(points, days):
    """One weather call and one air call for ALL points on the route.
    `days` = how many days of forecast we need, counted from today."""
    lats = ",".join(f"{p['lat']:.4f}" for p in points)
    lons = ",".join(f"{p['lon']:.4f}" for p in points)
    wx_tail = f"&forecast_days={min(days, 16)}&timezone=Asia%2FKolkata"   # weather: up to 16 days
    air_tail = f"&forecast_days={min(days, 7)}&timezone=Asia%2FKolkata"   # air quality: up to 7 days

    wx = get_json(
        f"https://api.open-meteo.com/v1/forecast?latitude={lats}&longitude={lons}"
        f"&hourly=visibility{wx_tail}"
    )
    if isinstance(wx, dict):
        wx = [wx]
    vis = [dict(zip(w["hourly"]["time"], w["hourly"]["visibility"])) for w in wx]

    air = [{} for _ in points]          # if the air service fails, fog still works
    try:
        aq = get_json(
            f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lats}"
            f"&longitude={lons}&hourly=pm2_5,us_aqi{air_tail}"
        )
        if isinstance(aq, dict):
            aq = [aq]
        air = [
            {t: {"aqi": a, "pm2_5": p}
             for t, a, p in zip(w["hourly"]["time"], w["hourly"]["us_aqi"], w["hourly"]["pm2_5"])}
            for w in aq
        ]
    except Exception:
        pass
    return vis, air


# ---------- feature A: route + time-shifted departure planner ----------

def plan(origin, destination, vehicle, day, sensitive):
    if vehicle not in FOG_LIMITS:
        vehicle = "car"
    if not 0 <= day <= MAX_DAYS:
        raise ValueError(f"Choose a date within the next {MAX_DAYS} days.")
    a, b = geocode(origin), geocode(destination)
    straight = haversine_km(a, b)
    if straight < 2:
        raise ValueError("Origin and destination are the same place.")
    road_km = straight * ROAD_FACTOR
    if road_km > MAX_ROAD_KM:
        raise ValueError("Trips up to about 600 km are supported.")
    hours_total = road_km / SPEED_KMH[vehicle]

    points = []
    for i in range(N_POINTS):
        f = i / (N_POINTS - 1)
        points.append({
            "f": f,
            "lat": a["lat"] + f * (b["lat"] - a["lat"]),
            "lon": a["lon"] + f * (b["lon"] - a["lon"]),
        })
    vis, air = fetch_grids(points, day + 2)         # trip day plus the next day for late arrivals

    now = datetime.now(IST)
    base = (now + timedelta(days=day)).replace(hour=0, minute=0, second=0, microsecond=0)
    first = max(5, now.hour + 1) if day == 0 else 5

    departures, keys, tried = [], [], 0
    for h in range(first, 22):                      # leave between 05:00 and 21:00
        tried += 1
        dep = base + timedelta(hours=h)
        pts, ranks = [], []
        for i, p in enumerate(points):
            eta = dep + timedelta(hours=hours_total * p["f"])
            key = (eta + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:00")
            v = vis[i].get(key)
            ad = air[i].get(key, {})
            fr = fog_rank(v, vehicle)
            ar = air_rank(ad.get("aqi"), sensitive)
            ranks.append(max(fr, ar))
            pts.append({
                "eta": eta.strftime("%H:%M"),
                "visibility_m": v,
                "aqi": ad.get("aqi"),
                "pm2_5": ad.get("pm2_5"),
                "fog": LABELS[fr],
                "air": LABELS[ar],
            })
        if any(x["visibility_m"] is None for x in pts):
            continue                                # no visibility forecast for this hour: never guess "Go"
        wf = max(LABELS.index(x["fog"]) for x in pts)
        wa = max(LABELS.index(x["air"]) for x in pts)
        vs = [x["visibility_m"] for x in pts if x["visibility_m"] is not None]
        aq = [x["aqi"] for x in pts if x["aqi"] is not None]
        departures.append({
            "depart": f"{h:02d}:00",
            "verdict": LABELS[max(ranks)],
            "fog": LABELS[wf],
            "air": LABELS[wa],
            "worst_visibility_m": min(vs) if vs else None,
            "worst_aqi": max(aq) if aq else None,
            "points": pts,
        })
        keys.append((max(ranks), sum(ranks), h))    # best = lowest worst-case, then lowest total

    if tried and not departures:
        raise ValueError("The visibility forecast does not reach that date for this route yet. "
                         "Please try a nearer date.")

    result = {
        "mode": "trip",
        "origin": a["name"],
        "destination": b["name"],
        "vehicle": vehicle,
        "date": base.strftime("%Y-%m-%d"),
        "day_offset": day,
        "reliability": "high" if day <= 2 else ("medium" if day <= 4 else "low"),
        "sensitive": sensitive,
        "distance_km": round(road_km),
        "duration_h": round(hours_total, 1),
        "route": [{"lat": round(p["lat"], 4), "lon": round(p["lon"], 4)} for p in points],
        "departures": departures,
        "best_index": None,
        "day_verdict": None,
        "disclaimer": DISCLAIMER,
    }
    if not departures:
        return result

    best_index = keys.index(min(keys))
    best_rank = keys[best_index][0]
    # The day is judged by its best departure: "Not recommended" only if even the
    # best time to leave is Wait or Avoid.
    if all(d["verdict"] == "Go" for d in departures):
        verdict = "Safe to travel"
    elif best_rank >= 2:
        verdict = "Not recommended"
    else:
        verdict = "Travel with care"
    result["day_verdict"] = verdict
    result["best_index"] = best_index
    return result


# ---------- walk mode: one place, best time to walk ----------

def walk_plan(place, day, sensitive):
    """Best hours for a walk in one place. A walk starting at hour H lasts about an hour,
    so each start hour is judged by the worse of the forecast at H:00 and at H+1:00."""
    if not place:
        raise ValueError("Enter a place for your walk.")
    if not 0 <= day <= MAX_DAYS:
        raise ValueError(f"Choose a date within the next {MAX_DAYS} days.")
    a = geocode(place)
    vis_grids, air_grids = fetch_grids([a], day + 2)
    vis, air = vis_grids[0], air_grids[0]

    now = datetime.now(IST)
    base = (now + timedelta(days=day)).replace(hour=0, minute=0, second=0, microsecond=0)
    day_str = base.strftime("%Y-%m-%d")
    first = max(5, now.hour + 1) if day == 0 else 5

    departures, hours, tried = [], [], 0
    for h in range(first, 22):                      # start a walk between 05:00 and 21:00
        tried += 1
        pair = []
        for hh in (h, h + 1):
            key = f"{day_str}T{hh:02d}:00"
            v = vis.get(key)
            if v is None:
                break
            ad = air.get(key, {})
            fr = rank_fog(v, WALK_FOG_LIMITS)
            ar = air_rank(ad.get("aqi"), sensitive)
            pair.append({"vis": v, "aqi": ad.get("aqi"), "pm": ad.get("pm2_5"), "fr": fr, "ar": ar})
        if len(pair) < 2:
            continue                                # no visibility forecast for this hour: never guess "Go"
        fr = max(x["fr"] for x in pair)
        ar = max(x["ar"] for x in pair)
        aqis = [x for x in pair if x["aqi"] is not None]
        top = max(aqis, key=lambda x: x["aqi"]) if aqis else None
        vmin = min(x["vis"] for x in pair)
        rank = max(fr, ar)
        departures.append({
            "depart": f"{h:02d}:00",
            "verdict": LABELS[rank],
            "fog": LABELS[fr],
            "air": LABELS[ar],
            "worst_visibility_m": vmin,
            "worst_aqi": top["aqi"] if top else None,
            "points": [{
                "eta": f"{h:02d}:00",
                "visibility_m": vmin,
                "aqi": top["aqi"] if top else None,
                "pm2_5": top["pm"] if top else None,
                "fog": LABELS[fr],
                "air": LABELS[ar],
            }],
        })
        hours.append((h, rank))

    if tried and not departures:
        raise ValueError("The visibility forecast does not reach that date for this place yet. "
                         "Please try a nearer date.")

    result = {
        "mode": "walk",
        "origin": a["name"],
        "destination": None,
        "vehicle": "walk",
        "date": day_str,
        "day_offset": day,
        "reliability": "high" if day <= 2 else ("medium" if day <= 4 else "low"),
        "sensitive": sensitive,
        "route": [{"lat": round(a["lat"], 4), "lon": round(a["lon"], 4)}],
        "departures": departures,
        "best_index": None,
        "best_window": None,
        "day_verdict": None,
        "disclaimer": DISCLAIMER,
    }
    if not departures:
        return result

    # Best window = the longest run of consecutive hours that share the best level of the day
    # (earliest one if there is a tie).
    best_rank = min(r for _, r in hours)
    runs, run = [], []
    for h, r in hours:
        if r == best_rank and run and h == run[-1] + 1:
            run.append(h)
        elif r == best_rank:
            if run:
                runs.append(run)
            run = [h]
        else:
            if run:
                runs.append(run)
            run = []
    if run:
        runs.append(run)
    best_run = max(runs, key=lambda rn: (len(rn), -rn[0]))

    result["best_index"] = [int(d["depart"][:2]) for d in departures].index(best_run[0])
    result["best_window"] = {"from": f"{best_run[0]:02d}:00", "to": f"{best_run[-1] + 1:02d}:00"}
    result["day_verdict"] = ("Good day for a walk" if best_rank == 0
                             else "Walk with care" if best_rank == 1
                             else "Better to skip the walk")
    return result


# ---------- feature F: watch a trip + daily email alerts ----------

def save_watch(body):
    import boto3

    email = str(body.get("email", "")).strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 120:
        raise ValueError("Please enter a valid email address.")
    origin, destination = clean(body.get("origin")), clean(body.get("destination"))
    if not origin or not destination:
        raise ValueError("Origin and destination are required.")
    vehicle = body.get("vehicle") if body.get("vehicle") in FOG_LIMITS else "car"
    sensitive = bool(body.get("sensitive"))
    date = clean(body.get("date"), 10)
    if day_offset(date) < 1:
        raise ValueError("Pick tomorrow or a later date to watch a trip.")
    geocode(origin)
    geocode(destination)                            # reject places that do not exist

    trip_id = hashlib.sha1(
        f"{email}|{origin.lower()}|{destination.lower()}|{vehicle}|{sensitive}|{date}".encode()
    ).hexdigest()
    boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"]).put_item(Item={
        "trip_id": trip_id,
        "email": email,
        "origin": origin,
        "destination": destination,
        "vehicle": vehicle,
        "sensitive": sensitive,
        "date": date,
        "created": datetime.now(IST).isoformat(timespec="seconds"),
    })
    # Each person gets only their own alerts through a filter on their email.
    # SNS first sends a confirmation email that they must click.
    boto3.client("sns").subscribe(
        TopicArn=os.environ["TOPIC_ARN"],
        Protocol="email",
        Endpoint=email,
        Attributes={"FilterPolicy": json.dumps({"email": [email]})},
    )
    return respond(200, {"ok": True})


def build_email(r):
    best = r["departures"][r["best_index"]]
    return "\n".join([
        f"Hazeway advisory for {r['date']} (tomorrow)",
        f"Trip: {r['origin']} to {r['destination']} ({r['vehicle']})",
        f"Overall: {r['day_verdict']}",
        f"Best departure: {best['depart']} ({best['verdict']})",
        f"Worst on your route if you leave then: visibility {best['worst_visibility_m']} m, "
        f"AQI {best['worst_aqi']} (US scale)",
        "",
        DISCLAIMER,
        "To stop these emails, use the unsubscribe link at the bottom of this message.",
    ])


def run_alerts():
    import boto3

    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    sns = boto3.client("sns")
    items = table.scan(Limit=50).get("Items", [])   # demo scale: first 50 watches
    today = datetime.now(IST).date().isoformat()
    tomorrow = (datetime.now(IST).date() + timedelta(days=1)).isoformat()
    cache, sent = {}, 0
    for it in items:
        trip_date = it.get("date")
        if trip_date and trip_date != tomorrow:     # only alert the evening before the trip date
            if trip_date < today:                   # that trip is over: tidy up
                table.delete_item(Key={"trip_id": it["trip_id"]})
            continue
        key = (it["origin"], it["destination"], it["vehicle"], bool(it.get("sensitive")))
        if key not in cache:
            try:
                cache[key] = plan(key[0], key[1], key[2], 1, key[3])    # day=1 means tomorrow
            except Exception:
                cache[key] = None
        r = cache[key]
        if not r or not r["departures"] or r["day_verdict"] == "Safe to travel":
            continue
        subject = f"Hazeway: {r['origin']} to {r['destination']} tomorrow - {r['day_verdict']}"
        sns.publish(
            TopicArn=os.environ["TOPIC_ARN"],
            Subject=subject.encode("ascii", "ignore").decode()[:95],   # SNS subjects must be ASCII
            Message=build_email(r),
            MessageAttributes={"email": {"DataType": "String", "StringValue": it["email"]}},
        )
        sent += 1
    return {"checked": len(items), "sent": sent}


# ---------- entry point ----------

def lambda_handler(event, context):
    if event.get("source") == "aws.events":         # the daily EventBridge schedule
        return run_alerts()

    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    if method == "OPTIONS":
        return respond(204, None)
    try:
        if method == "POST":
            return save_watch(json.loads(event.get("body") or "{}"))
        p = event.get("queryStringParameters") or {}
        offset = day_offset(clean(p.get("date"), 10)) if p.get("date") else 1   # default: tomorrow
        if p.get("mode") == "walk":
            return respond(200, walk_plan(clean(p.get("place")), offset, p.get("sensitive") == "1"))
        return respond(200, plan(
            clean(p.get("origin")),
            clean(p.get("destination")),
            clean(p.get("vehicle", "car")).lower(),
            offset,
            p.get("sensitive") == "1",
        ))
    except ValueError as e:
        return respond(400, {"error": str(e)})
    except Exception:
        return respond(500, {"error": "Something went wrong. Please try again."})
