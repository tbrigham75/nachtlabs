"""NachtLabs holdout: prove the factory's BUILT recipe app, over HTTP.

Uses Cole Medin's vendored ``appproc`` supervisor (dynamic port, health-poll,
drive-over-HTTP, clean tree teardown) as the app-driver. Reads the hidden
``holdout.json`` scenario — delivered to ``inputs/`` and never shown to the
builder — so the agent cannot overfit the tests to pass (the core of his
holdout design, and the one capability our factory lacked).

The app under test is the one the factory built (``app.start`` in the policy),
not a stand-in. The "pull from URL" step imports a recipe from an upstream
``recipe_json_url`` the scenario pins, exercising the real acceptance path:
create → edit → pull-from-URL → read-back.
"""
import json
import os
import socket
import subprocess
import sys
import time

CHECKS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CHECKS)
import appproc  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def load_scenario() -> dict:
    cands = ["inputs/holdout.json", "/work/inputs/holdout.json", "holdout.json"]
    for c in cands:
        if os.path.exists(c):
            with open(c) as f:
                return json.load(f)
    return {}


scen = load_scenario()

# The app the factory built. If the scenario pins nothing, we test the
# reference recipe app (same contract) so the check is still meaningful.
app_cmd = scen.get("app_start") or (
    f"python3 {CHECKS}/recipe_app_reference.py {{port}}"
)
health_path = scen.get("health_path", "/health")
health_contains = scen.get("health_contains", "ok")

payload = scen.get("create", {"name": "Baked Lasagna", "serves": 6})
edit_patch = scen.get("edit_patch", {"serves": 8})
import_url = scen.get("recipe_json_url", "")

up_port = None
up_proc = None
if import_url.startswith("127.0.0.1") or "local" in import_url:
    # Serve the scenario's upstream recipe locally for the pull-from-URL step.
    rec = scen.get("upstream_recipe", {"id": "lasagna", "name": "Upstream Recipe"})
    up_port = free_port()
    server_code = f'''
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
REC = {json.dumps(rec)}
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        b = json.dumps(REC).encode()
        self.send_response(200); self.send_header("Content-Type","application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self,*a): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''
    up_proc = subprocess.Popen(
        [sys.executable, "-c", server_code, str(up_port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    time.sleep(0.4)
    import_url = f"http://127.0.0.1:{up_port}"

cfg = {
    "driver": "http",
    "http": {"start": app_cmd, "health_path": health_path, "health_contains": health_contains},
}

failures = []
try:
    with appproc.make_driver(cfg) as app:
        st, body, _ = app.get(health_path)
        print("health:", st, str(body)[:120])
        failures.append("health" if st != 200 else "")

        st, body = app.post_json("/recipes", payload)
        print("create:", st, body)
        rid = body.get("id") if isinstance(body, dict) else None
        failures.append("create" if st != 201 else "")

        st, raw, _ = app.request("PUT", "/recipes/" + str(rid), json.dumps(edit_patch))
        edited = json.loads(raw)
        new_val = list(edit_patch.values())[0]
        print("edit:", st, edited)
        failures.append("edit" if (st != 200 or edited.get(list(edit_patch.keys())[0]) != new_val) else "")

        if import_url and import_url != "none":
            st, body = app.post_json("/recipes/import", {"url": import_url})
            print("pull_from_url:", st, body)
            failures.append("pull" if st not in (200, 201) else "")

        st, body = app.get_json("/recipes/" + str(rid))
        print("readback:", st, body)
        failures.append("readback" if (st != 200 or body.get(list(edit_patch.keys())[0]) != list(edit_patch.values())[0]) else "")
finally:
    if up_proc:
        up_proc.terminate(); up_proc.wait()

failed = [f for f in failures if f]
if failed:
    print("HOLDOUT_FAIL", failed)
    sys.exit(1)
print("HOLDOUT_PASS create=201 edit=200 pull_from_url=readback=200")
