#!/usr/bin/env python3
"""NachtLabs mail relay.

Accepts POST /send with JSON {recipient, subject, body} and sends it through
the Composio CLI (GMAIL_SEND_EMAIL, account 'nl'). Keeps the Composio OAuth
token on the host so the worker container stays secret-free: the worker just
POSTs an email here over the local bridge (172.19.0.1).

Auth: Bearer <NL_RELAY_TOKEN> (constant-time compare). Stdlib only.
"""
import hmac
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLI = os.environ.get("NL_RELAY_CLI", os.path.expanduser("~/.composio/composio"))
FROM_EMAIL = os.environ.get("NL_RELAY_FROM", "brighamt@gmail.com")
ACCOUNT = os.environ.get("NL_RELAY_ACCOUNT", "nl")
TOKEN_FILE = os.environ.get("NL_RELAY_TOKEN_FILE", "")
TOKEN = os.environ.get("NL_RELAY_TOKEN", "")
if not TOKEN and TOKEN_FILE:
    # Preferred path: bearer token lives in a 600 file outside the repo
    # (never committed, never in the process env).
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as _f:
            TOKEN = _f.read().strip()
    except OSError:
        TOKEN = ""
PORT = int(os.environ.get("NL_RELAY_PORT", "8791"))
TIMEOUT = int(os.environ.get("NL_RELAY_TIMEOUT", "120"))


def send_email(recipient: str, subject: str, body: str):
    """Send one message via the Composio CLI. Returns (ok, detail_dict)."""
    payload = {
        "recipient_email": recipient,
        "from_email": FROM_EMAIL,
        "subject": subject,
        "body": body,
        "is_html": False,
        "include_signature": False,
    }
    try:
        p = subprocess.run(
            [CLI, "execute", "GMAIL_SEND_EMAIL", "--account", ACCOUNT,
             "-d", json.dumps(payload)],
            capture_output=True, text=True, timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False, {"error": "cli timeout"}
    out = (p.stdout or "").strip()
    try:
        data = json.loads(out)
    except Exception:
        data = {"raw": out[:500] or p.stderr[:300]}
    ok = p.returncode == 0 and data.get("successful") is True
    return ok, data


class Handler(BaseHTTPRequestHandler):
    def _reply(self, code: int, obj: dict) -> None:
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self) -> None:  # health check
        if self.path.rstrip("/") in ("", "/health"):
            self._reply(200, {"service": "nachtlabs-mail-relay", "ok": True})
        else:
            self._reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/send":
            self._reply(404, {"error": "not found"})
            return
        if TOKEN:
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth, "Bearer " + TOKEN):
                self._reply(401, {"error": "unauthorized"})
                return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n) if n else b"{}"
            body = json.loads(raw or b"{}")
        except Exception:
            self._reply(400, {"error": "bad json"})
            return
        recipient = (body.get("recipient") or "").strip()
        subject = body.get("subject") or "[NachtLabs] update"
        mail_body = body.get("body") or ""
        if not recipient:
            self._reply(400, {"error": "recipient required"})
            return
        ok, data = send_email(recipient, subject, mail_body)
        if ok:
            inner = data.get("data") if isinstance(data, dict) else None
            msg_id = inner.get("id") if isinstance(inner, dict) else None
            self._reply(200, {"ok": True, "id": msg_id})
            print(f"sent to {recipient} message-id={msg_id}", flush=True)
        else:
            detail = (data.get("error") or str(data))[:400]
            self._reply(502, {"ok": False, "detail": detail})
            print(f"send FAILED to {recipient}: {detail}", flush=True)

    def log_message(self, format: str, *args: object) -> None:  # keep stdout quiet
        pass


def main() -> None:
    if not os.path.exists(CLI):
        raise SystemExit(f"CLI not found at {CLI}")
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"nachtlabs-mail-relay listening on 0.0.0.0:{PORT} from={FROM_EMAIL} acct={ACCOUNT}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
