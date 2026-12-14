# ruff: noqa: INP001  # Standalone script run by the spread test, not a package module.
"""Minimal stand-in for a Loki push API that records received log lines."""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

OUTPUT_FILE = Path(sys.argv[1])


class LokiPushHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        payload = json.loads(body)
        with OUTPUT_FILE.open("a") as output:
            for stream in payload["streams"]:
                labels = json.dumps(stream["stream"], sort_keys=True)
                for _, line in stream["values"]:
                    output.write(f"{labels} {line}\n")
        self.send_response(204)
        self.end_headers()


HTTPServer(("127.0.0.1", 3100), LokiPushHandler).serve_forever()
