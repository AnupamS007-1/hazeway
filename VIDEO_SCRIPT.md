# Hazeway demo video: transcript

Narration script for the demo video (https://youtu.be/NprcHxPyv9s), by Anupam Sharma, Northstar Dev.

## About the project
Hi, I'm Anupam from team Northstar Dev. Every winter, fog and smog make roads across north India dangerous. Weather apps give you a forecast, but they don't tell you whether it's safe for you to leave, on your vehicle, at your time. Hazeway does. Know before you go.

## Trip demo
I enter a start, a destination, a date up to seven days ahead, and my vehicle. Hazeway checks fog visibility and air quality at six points along the route, at the time I'd actually reach each point.

It gives a clear verdict and the best time to leave.

Every departure hour from 5 AM to 9 PM is rated. The fog and the lamp posts at the top change with the visibility for the hour I pick.

Fog and smog are scored separately. The final verdict is the worse of the two. The map colours the route by risk.

It works in Hindi and English, and I can share the plan on WhatsApp.

## Walk mode and sensitive mode
Walk mode finds the best window for a walk, with stricter fog limits for people on foot. Sensitive person mode tightens the smog limits for children, elderly people and people with asthma.

## Tech stack and architecture
The frontend is a single HTML page with JavaScript and Leaflet maps. The backend is one Python function. It gets forecasts from Open-Meteo, scores every departure hour, and returns the verdict. On AWS, it runs as a Lambda function behind an API Gateway HTTP API, with DynamoDB and SNS for email alerts and an EventBridge schedule for the daily check.

## How I used AWS
I used AWS SAM, AWS's open-source framework. This one template (infra/template.yaml) defines the whole backend as code: the Lambda function, the HTTP API, the DynamoDB table, the SNS topic, and the daily EventBridge schedule.

I validated the template with the SAM CLI (`sam validate --template-file template.yaml --region ap-south-1 --lint`) and built it (`sam build --template-file template.yaml`).

This is the Lambda handler (backend/lambda_function.py). Here it runs locally, receiving the same event format API Gateway sends, and it's serving the app. My college AWS lab blocked Lambda and DynamoDB, so I couldn't deploy to the cloud during the event, but the template is ready for `sam deploy`.

## Learning and close
I learned how to design a serverless backend, define infrastructure as code with SAM, and turn raw forecast data into a decision people can act on. Hazeway: know before you go. Thank you.