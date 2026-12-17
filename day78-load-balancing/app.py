"""Tiny HTTP inference simulator (no GPU, no actual model)."""
import json
import os
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BACKEND_NAME = os.environ.get("BACKEND_NAME", "local")
SLOW_FACTOR = float(os.environ.get("SLOW_FACTOR", "1.0"))
PORT = int(os.environ.get("PORT", "8000"))


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Backend", BACKEND_NAME)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path)
        if path.path == "/health":
            return self._send(200, {"status": "healthy", "backend": BACKEND_NAME})
        if path.path == "/v1/models":
            return self._send(200, {"data": [{"id": "simulated-inference-model", "object": "model"}], "backend": BACKEND_NAME})
        if path.path != "/infer":
            return self._send(404, {"error": "not found", "try": ["/health", "/infer?delay=0.5", "/v1/models"]})
        try:
            base_delay = float(parse_qs(path.query).get("delay", ["0"])[0])
            if not 0 <= base_delay <= 10:
                raise ValueError
        except ValueError:
            return self._send(400, {"error": "delay must be between 0 and 10 seconds"})
        actual_delay = base_delay * SLOW_FACTOR
        time.sleep(actual_delay)
        self._send(200, {
            "backend": BACKEND_NAME,
            "simulated_delay_seconds": actual_delay,
            "message": "This is a simulated inference response (no LLM/GPU).",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        })

    def log_message(self, fmt, *args):
        print(f"[{BACKEND_NAME}] {self.address_string()} {fmt % args}", flush=True)


if __name__ == "__main__":
    print(f"Starting {BACKEND_NAME} on :{PORT} (slow factor {SLOW_FACTOR})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
