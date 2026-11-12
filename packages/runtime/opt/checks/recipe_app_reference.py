
"""Recipe web app being built by the factory (the acceptance target).

Stdlib only, in-memory. Endpoints the holdout checks: create, edit,
GET, and pull a recipe in from a URL.
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = {}
IMPORT_SOURCE = None  # set via env by the holdout to a local url it serves as "the internet"

class H(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"status": "ok", "app": "recipes"})
        if self.path.startswith("/recipes/"):
            rid = self.path.split("/")[2]
            return self._send(200, DB[rid]) if rid in DB else self._send(404, {"error": "not found"})
        return self._send(404, {"error": "unknown"})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/recipes":
            rid = data.get("id") or "r1"
            DB[rid] = {"id": rid, **data}
            return self._send(201, DB[rid])
        if self.path == "/recipes/import":
            # Pull a recipe in from a URL (the "from URLs" part of the acceptance).
            url = data.get("url")
            if not url:
                return self._send(400, {"error": "url required"})
            import urllib.request
            fetched = urllib.request.urlopen(url, timeout=10).read().decode()
            rec = json.loads(fetched)
            rid = rec.get("id", "imported")
            DB[rid] = {"id": rid, "source_url": url, "imported": True, **rec}
            return self._send(201, DB[rid])
        return self._send(404, {"error": "unknown"})
    def do_PUT(self):
        if self.path.startswith("/recipes/"):
            rid = self.path.split("/")[2]
            n = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(n) or b"{}")
            if rid not in DB:
                return self._send(404, {"error": "not found"})
            DB[rid].update({k: v for k, v in data.items() if k != "id"})
            return self._send(200, DB[rid])
        return self._send(404, {"error": "unknown"})
    def log_message(self, *a):
        pass

if __name__ == "__main__":
    import sys
    port = int(sys.argv[1])
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
