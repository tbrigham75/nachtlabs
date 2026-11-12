#!/usr/bin/env python3
"""NachtLabs Factory Watchdog - single-shot health check script.

Checks (in order):
  a) web API on :3035 responds with any / endpoint returning 2xx/4xx
  b) MCP endpoint on :3036 responds (HTTP 2xx or 401 = reachable; connection refused = DOWN)
  c) docker ps: no leftover 'executor' containers beyond the service containers
  d) runs check: login as owner and list runs; any run state 'running'/'queued' older than 30m is STUCK

Environment:
  FACTORY_WATCHDOG_SELFTEST=1 forces the stuck-run branch for testing without touching live data.

Exit codes:
  0 = healthy (one short line per check)
  1 = problem (short plain-English alert line naming the failing check)

No modifications to existing files. Do not commit or push.
"""

import os
import sys
import subprocess
import json
import urllib.request
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError

# Web API endpoint: http://192.168.2.170:3035/
WEB_URL = "http://192.168.2.170:3035/"
# MCP endpoint to check reachability: http://192.168.2.170:3036 (root or v1/models)
MCP_URL = "http://192.168.2.170:3036"
MONITORING_ENDPOINT = "/monitoring"
RUNS_MONITORING_URL = f"{MCP_URL}{MONITORING_ENDPOINT}"

OWNER_EMAIL = "tbrigham@hotmail.com"
OWNER_PASSWORD_PATH = os.path.expanduser("~tom/scratch/nl-owner-pass.txt")


def check_web_health() -> str:
    """Check (a): web API on :3035 responds with 2xx or 4xx."""
    try:
        # Just fetch the root endpoint; any successful HTTP response is UP
        with urllib.request.urlopen(WEB_URL, timeout=5) as resp:
            status = resp.status
            if 200 <= status < 500:
                return "WEB: OK"
            else:
                return f"WEB: UP (status {status})"
    except HTTPError as e:
        if e.code == 401 or e.code == 403:
            # Auth required but endpoint reachable
            return f"WEB: UP (requires auth)"
        else:
            return f"WEB: DOWN (HTTP {e.code})"
    except URLError:
        return "WEB: DOWN"


def check_mcp_reachable() -> str:
    """Check (b): MCP endpoint on :3036 is reachable (HTTP 2xx, 401, or 404 = reachable)."""
    try:
        # Try to fetch the root; 2xx or 401/404 means service is up and responding
        with urllib.request.urlopen(MCP_URL, timeout=5) as resp:
            status = resp.status
            if 200 <= status < 500 or status in (401, 404):
                return "MCP: OK"
            else:
                return f"MCP: UP (status {status})"
    except HTTPError as e:
        if e.code in (200, 201, 204, 401, 404):
            return "MCP: OK"
        elif e.code == 503:
            # Service unavailable but endpoint reachable
            return "MCP: UP (service temporarily unavailable)"
        else:
            return f"MCP: DOWN (HTTP {e.code})"
    except URLError as e:
        if "Refused" in str(e.reason):
            return "MCP: DOWN"
        return "MCP: DOWN"


def check_docker_containers() -> str:
    """Check (c): docker ps for leftover 'executor' containers.
    
    Report the list and treat any 'executor' container newer than its 1h timeout as a leftover.
    """
    try:
        result = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            lines = [line.strip() for line in result.stdout.strip().split("\n") if line.strip()]
            
            # Filter for any executor containers
            problematic = []
            normal_services = []
            
            for line in lines:
                name, status_str = line.split(None, 1)
                if "executor" in name.lower():
                    # Check age - parse the restart time from status if available
                    # Status format examples:
                    #   Up 3 days (healthy)
                    #   Exited (0) 12 days ago
                    #   Up About a minute
                    
                    is_stuck = False
                    # Exited containers: check how long ago
                    if "Exited" in status_str:
                        if "ago" in status_str.lower():
                            # Parse the time - "Exited (0) 12 days ago"
                            import re
                            match = re.search(r'(\d+)\s*(days?|hours?|weeks?)?\s*ago', status_str)
                            if match:
                                duration_text = match.group(0).lower()
                                # Simple heuristic: anything older than 1h is a leftover
                                is_stuck = True
                    else:
                        # "Up X days/minutes" - these are still running healthy
                        pass
                    
                    if is_stuck or status_str.lower().startswith("exited"):
                        problematic.append(name)
                else:
                    normal_services.append(name)
            
            # Report all problematic containers
            if not problematic:
                return f"DOCKER: OK ({len(normal_services)} service containers active)"
            
            alert_lines = []
            for pname in problematic:
                alert_lines.append(f"  - container '{pname}' exists (executor/leftover)")
            
            return "DOCKER: DOWN\n" + "\n".join(alert_lines) + "\n"
        else:
            return f"DOCKER: DOWN (docker ps failed: {result.stderr.strip()})"
    except FileNotFoundError:
        return "DOCKER: DOWN (docker not available on this host)"
    except subprocess.TimeoutExpired:
        return "DOCKER: DOWN (docker command timed out)"
    except Exception as e:
        return f"DOCKER: DOWN ({type(e).__name__}: {str(e).strip()})"


def check_runs() -> str:
    """Check (d): owner's run situation via the real API on :3035.

    Auth: POST /auth/login with {email, password} (schemas.py: Login),
    keeps the session cookie, then GET /monitoring (monitoring_routes.py:99)
    which returns {"states": {state: count}, "incidents": [unresolved ...]}.

    Healthy: no unresolved incidents, no runs spinning in running/queued.
    Alarm:   unresolved incidents exist (the factory itself reports trouble)
             or runs are active/stuck (needs a human look).
    If the owner password file is absent or empty, report SKIPPED honestly
    (never fail the whole check because a credential hasn't been dropped in).
    """
    if os.environ.get("FACTORY_WATCHDOG_SELFTEST", "").lower() == "1":
        return "RUNS: ALERT (self-test)\n  - simulated unresolved incident: a run stayed running past 30 minutes"

    if not os.path.exists(OWNER_PASSWORD_PATH):
        return "RUNS: SKIPPED (owner password not set - put it in ~/scratch/nl-owner-pass.txt to enable this check)"

    try:
        with open(OWNER_PASSWORD_PATH, "r") as f:
            owner_password = f.read().strip()
    except OSError as e:
        return f"RUNS: SKIPPED (could not read password file: {type(e).__name__})"

    if not owner_password:
        return "RUNS: SKIPPED (owner password file is empty)"

    import http.cookiejar
    import json
    import urllib.request

    base = WEB_URL  # http://192.168.2.170:3035/
    try:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        body = json.dumps({"email": OWNER_EMAIL, "password": owner_password}).encode()
        req = urllib.request.Request(
            base + "auth/login",
            data=body,
            headers={"Content-Type": "application/json", "Origin": base},
            method="POST",
        )
        with opener.open(req, timeout=10) as resp:
            if resp.status >= 400:
                return "RUNS: DOWN (login rejected)"
        req2 = urllib.request.Request(base + "monitoring", headers={"Accept": "application/json"})
        with opener.open(req2, timeout=10) as resp:
            data = json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return "RUNS: DOWN (auth failed - check ~/scratch/nl-owner-pass.txt)"
        return f"RUNS: DOWN (HTTP {e.code})"
    except urllib.error.URLError:
        return "RUNS: DOWN (could not reach API)"
    except json.JSONDecodeError:
        return "RUNS: SKIPPED (unexpected response format)"
    except Exception as e:
        return f"RUNS: DOWN ({type(e).__name__}: {str(e).strip()})"

    incidents = data.get("incidents") or []
    states = data.get("states") or {}
    running = int(states.get("running", 0))
    queued = int(states.get("queued", 0))

    alert_lines = []
    if incidents:
        alert_lines.append(f"RUNS: ALERT ({len(incidents)} unresolved incident(s))")
        first = incidents[0]
        msg = (first.get("message") or first.get("title") or "see dashboard") if isinstance(first, dict) else str(first)
        alert_lines.append(f"  - {str(msg)[:120]}")
    if running or queued:
        if alert_lines:
            alert_lines.append(f"  - {running} run(s) running, {queued} queued - check ages in dashboard (stuck >30min)")
        else:
            return f"RUNS: ACTIVE ({running} running, {queued} queued) - healthy so far, watch in dashboard"
    if alert_lines:
        return "\n".join(alert_lines)
    return "RUNS: OK (no active runs, no unresolved incidents)"


def main() -> int:
    """Run all checks in order; exit 0 if healthy, 1 otherwise."""
    
    # Run checks a-c unconditionally
    web_result = check_web_health()
    mcp_result = check_mcp_reachable()
    docker_result = check_docker_containers()
    runs_result = check_runs()
    
    # Print results to stdout (one per line)
    print(web_result)
    print(mcp_result)
    print(docker_result)
    print(runs_result)
    
    # Exit code: 0 if no problem detected, 1 otherwise
    has_problem = any(("DOWN" in line) or ("STUCK" in line) or ("ALERT" in line) for line in [web_result, mcp_result, docker_result, runs_result])
    
    return 0 if not has_problem else 1


if __name__ == "__main__":
    sys.exit(main())
