"""Run the Hazeway Lambda handler on your own computer (no Docker, no AWS account).

    python local_server.py          # serves http://localhost:8000

It turns each browser request into the same event an API Gateway HTTP API (v2)
sends to Lambda, calls lambda_function.lambda_handler, and returns its response.
Set API_URL in frontend/index.html to "http://localhost:8000".
The Watch (email alerts) feature needs real DynamoDB and SNS, so it is off here.
"""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qsl

import lambda_function


class Handler(BaseHTTPRequestHandler):
    def _run(self, method):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else None
        event = {
            "version": "2.0",
            "rawPath": parsed.path,
            "queryStringParameters": dict(parse_qsl(parsed.query)) or None,
            "requestContext": {"http": {"method": method, "path": parsed.path}},
            "body": body,
            "isBase64Encoded": False,
        }
        try:
            res = lambda_function.lambda_handler(event, None)
        except Exception as exc:  # keep the dev server alive
            res = {"statusCode": 500, "headers": {}, "body": json.dumps({"error": str(exc)})}
        self.send_response(res.get("statusCode", 200))
        for k, v in (res.get("headers") or {}).items():
            self.send_header(k, v)
        payload = (res.get("body") or "").encode()
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._run("GET")

    def do_POST(self):
        self._run("POST")

    def do_OPTIONS(self):
        self._run("OPTIONS")


if __name__ == "__main__":
    print("Hazeway local API on http://localhost:8000  (Ctrl+C to stop)")
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
