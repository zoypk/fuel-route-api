"""Loopback-only OSRM-compatible fixture, not a routing service for real journeys."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import urlsplit
from .fixture import osrm_response


class FixtureServer(ThreadingHTTPServer):
    def __init__(self, address):
        super().__init__(address, Handler)
        self.calls = 0
        self.lock = Lock()
        self.daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health/":
            payload = {"status": "ok", "data_mode": "synthetic"}
        elif path == "/metrics/":
            with self.server.lock:
                payload = {"route_calls": self.server.calls, "data_mode": "synthetic"}
        elif path.startswith("/route/v1/driving/"):
            with self.server.lock:
                self.server.calls += 1
            try:
                coordinates = [tuple(map(float, part.split(","))) for part in path.rsplit("/", 1)[-1].split(";")]
                payload = osrm_response(coordinates)
            except ValueError:
                payload = {"code": "InvalidQuery"}
        else:
            self.send_error(404)
            return
        body = json.dumps(payload).encode()
        self.send_response(200 if payload.get("code", "Ok") == "Ok" else 400)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8999)
    args = parser.parse_args()
    with FixtureServer(("127.0.0.1", args.port)) as server:
        print(f"Synthetic fixture provider on 127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
