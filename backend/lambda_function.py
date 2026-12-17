import json
import urllib.request
import urllib.parse
from datetime import datetime, timezone, timedelta

def get_json(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())

def classify(v):
    if v < 200:
        return "Avoid"
    if v < 500:
        return "Wait"
    if v < 1000:
        return "Caution"
    return "Go"

def lambda_handler(event, context):
    params = event.get("queryStringParameters") or {}
    city = params.get("city", "Meerut")

    geo_url = ("https://geocoding-api.open-meteo.com/v1/search?count=1&name="
               + urllib.parse.quote(city))
    geo = get_json(geo_url)
    if not geo.get("results"):
        return respond(404, {"error": "City not found"})
    place = geo["results"][0]

    wx_url = ("https://api.open-meteo.com/v1/forecast"
              f"?latitude={place['latitude']}&longitude={place['longitude']}"
              "&hourly=visibility&forecast_days=2&timezone=Asia%2FKolkata")
    hourly = get_json(wx_url)["hourly"]

    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist).strftime("%Y-%m-%dT%H:00")
    start = hourly["time"].index(now)

    times = hourly["time"][start:start + 12]
    vis = hourly["visibility"][start:start + 12]
    worst = min(vis)

    return respond(200, {
        "city": place["name"],
        "verdict": classify(worst),
        "worst_visibility_m": worst,
        "worst_hour": times[vis.index(worst)],
        "next_12_hours": [{"time": t, "visibility_m": v, "verdict": classify(v)}
                          for t, v in zip(times, vis)],
    })

def respond(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json",
                    "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body),
    }
