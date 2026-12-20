# Hazeway

**Know before you go.** Hazeway tells you whether it is safe to travel, or to go for a walk, on a given day. It reads the fog and air-quality forecast along your route, and shows the best hour to leave.

Built by **Northstar Dev** for the WeMakeDevs x AWS Winter Hacks (Fog Mode).

## What it does

- **Trip mode:** enter a start, a destination, a date (up to 7 days ahead) and a vehicle (car, two-wheeler, truck). Hazeway samples points along the route and checks visibility at the time you would actually pass each one. It rates every departure hour from 5 AM to 9 PM and recommends the best one.
- **Walk mode:** pick one place and a date. Hazeway finds the best window of hours for a walk, using stricter fog limits for pedestrians.
- **Smog and air quality:** PM2.5 and AQI are checked alongside fog. A "sensitive person" switch makes the limits stricter.
- **Route map:** a coloured route shows where the risky stretches are.
- **Hindi and English**, and a **WhatsApp share** button.
- **Email watch:** get an alert the evening before if tomorrow's trip looks unsafe (needs DynamoDB and SNS, so it runs only when deployed to AWS).

Forecasts come from [Open-Meteo](https://open-meteo.com) (free, no key). Maps use Leaflet and OpenStreetMap.

## How AWS is used

The backend is a single AWS Lambda function, defined with the open-source **AWS SAM** framework in `infra/template.yaml`:

| Piece | AWS service | Job |
|---|---|---|
| `backend/lambda_function.py` | Lambda (Python 3.12) | Geocodes, fetches forecasts, scores each departure, builds the verdict |
| HTTP API | API Gateway | Public endpoint the web page calls |
| `HazewayTrips` table | DynamoDB | Stores email watches |
| `hazeway-alerts` topic | SNS | Sends the alert emails |
| Daily schedule (7 PM IST) | EventBridge | Triggers the alert check |

```
Browser (frontend/index.html)
        |  GET /?origin=..&destination=..&date=..
        v
API Gateway (HTTP API) --> Lambda: lambda_function.lambda_handler
                              |-- Open-Meteo (geocode, fog, air quality)
                              |-- DynamoDB (watches)  --> SNS --> email
EventBridge (daily 7 PM IST) -+
```

## Run it locally (no AWS account needed)

You need Python 3.12 or newer and an internet connection.

```bash
# 1. Start the API: the same Lambda handler, behind a tiny local server
cd backend
python local_server.py          # http://localhost:8000

# 2. In frontend/index.html set:  const API_URL = "http://localhost:8000";
#    then open frontend/index.html in your browser.
```

The email watch feature is off locally because it needs DynamoDB and SNS.

### Check and build the AWS template with AWS SAM CLI

```bash
pip install aws-sam-cli
cd infra
sam validate --template-file template.yaml --region ap-south-1 --lint
sam build --template-file template.yaml
```

## Deploy to AWS

```bash
cd infra
sam build
sam deploy --guided        # accept the defaults; copy the ApiUrl output
```

Put the `ApiUrl` output into `API_URL` in `frontend/index.html`.

## How the verdict works

Fog limits by visibility (below the first number is Avoid, then Wait, then Caution):

| Mode | Avoid | Wait | Caution |
|---|---|---|---|
| Car | under 200 m | under 500 m | under 1000 m |
| Two-wheeler | under 500 m | under 1000 m | under 2000 m |
| Truck | under 300 m | under 700 m | under 1000 m |
| Walk | under 50 m | under 200 m | under 500 m |

Air quality (US AQI): normal 100 / 150 / 200, sensitive 50 / 100 / 150. The final verdict is the worse of fog and air. The walking limits are our own design choice, loosely based on IMD fog categories.

## Notes and limits

- These are forecasts, not guarantees. Always follow local advisories and your own judgment.
- Routes are estimated from straight-line distance with a road factor, not real road routing. Maximum 600 km.
- Reliability drops for dates further ahead, and Hazeway says so on the page.
- Air quality uses Open-Meteo's US AQI scale, not India's CPCB scale.

## Built with

Python, AWS SAM, AWS Lambda, Open-Meteo, Leaflet, OpenStreetMap. The code was written with help from Claude (Anthropic).
