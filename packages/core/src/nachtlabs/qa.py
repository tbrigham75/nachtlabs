"""QA gate: user-simulation testing + bounded fix-loop + durable results.

This is the build-gate primitive. The API exposes it over HTTP, and the
workflow engine calls it during the validation stage so a run cannot be
reported complete until the user-simulation suite passes.

Design notes
------------
* Air-gapped / stdlib only: HTTP via ``urllib``, never a third-party client.
* The "fix" step is an explicit operator-supplied shell command that runs
  between attempts. The gate never guesses a fix; it tests, reports, and
  re-tests after the operator's fix is applied. That keeps the loop honest —
  a green gate means the tests actually pass, not that a patch was applied.
* Every attempt is recorded so the loop is auditable (red -> fix -> green).
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, Session

from nachtlabs.models import Base, Record

# --------------------------------------------------------------------------- #
# Test model
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class QAStep:
    name: str
    method: str
    path: str
    expected_status: int
    body: str | None = None


@dataclass
class QARunResult:
    target: str
    passed: bool
    total: int
    failures: list[dict[str, Any]]
    steps: list[dict[str, Any]]
    started_at: str
    finished_at: str


def brain_test_plan() -> list[QAStep]:
    """User-simulation plan for the brain app."""
    return [
        QAStep("app_shell", "GET", "/", 200),
        QAStep("health", "GET", "/api/health", 200),
        QAStep("notes_list", "GET", "/api/notes", 200),
        QAStep("search", "GET", "/api/search?q=test", 200),
        QAStep("notes_filtered", "GET", "/api/notes?tag=life", 200),
        QAStep("folders", "GET", "/api/folders", 200),
        QAStep("note_get", "GET", "/api/notes/daily-notes/2026-11-14", 200),
        QAStep("note_get_missing", "GET", "/api/notes/1999-01-01", 404),
        QAStep("note_create", "POST", "/api/notes", 200,
               body=json.dumps({"folder": "machine/qa", "title": "QA Gate Probe", "content": "probe"})),
        QAStep("note_delete_missing", "DELETE", "/api/notes/1999-01-01", 404),
        QAStep("path_traversal", "GET", "/api/notes/../../etc/passwd", 403),
    ]


def generic_test_plan() -> list[QAStep]:
    """Fallback plan for a target with unknown routes."""
    return [
        QAStep("app_shell", "GET", "/", 200),
        QAStep("health", "GET", "/api/health", 200),
    ]


QA_PLANS: dict[str, Callable[[], list[QAStep]]] = {
    "brain": brain_test_plan,
    "generic": generic_test_plan,
}


class QASession:
    def __init__(self, target: str, timeout: float = 15.0) -> None:
        self.target = target.rstrip("/")
        self.timeout = timeout

    async def _request(self, step: QAStep) -> tuple[int, str, str]:
        url = self.target + step.path
        headers = {"Accept": "application/json, text/html, */*"}
        data: bytes | None = None
        if step.body is not None:
            data = step.body.encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=step.method)

        def _do() -> tuple[int, str, str]:
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read(20000).decode("utf-8", errors="replace")
                    return resp.status, body, ""
            except urllib.error.HTTPError as e:
                body = e.read(20000).decode("utf-8", errors="replace")
                return e.code, body, ""
            except urllib.error.URLError as e:
                return 0, "", f"connection error: {e.reason}"
            except Exception as e:  # noqa: BLE001 — report, never crash the gate
                return 0, "", f"{type(e).__name__}: {e}"

        return await asyncio.to_thread(_do)

    async def run(self, steps: list[QAStep]) -> QARunResult:
        started = datetime.now(timezone.utc).isoformat()
        results: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        for step in steps:
            status, body, err = await self._request(step)
            ok = status == step.expected_status and err == ""
            record = {
                "name": step.name,
                "method": step.method,
                "path": step.path,
                "expected_status": step.expected_status,
                "status": status,
                "passed": ok,
                "error": err,
                "body_head": body[:200] if body else "",
            }
            results.append(record)
            if not ok:
                failures.append(
                    {
                        "name": step.name,
                        "method": step.method,
                        "path": step.path,
                        "expected": step.expected_status,
                        "got": status,
                        "error": err,
                        "body_head": body[:400] if body else "",
                    }
                )
        return QARunResult(
            target=self.target,
            passed=len(failures) == 0,
            total=len(steps),
            failures=failures,
            steps=results,
            started_at=started,
            finished_at=datetime.now(timezone.utc).isoformat(),
        )


# --------------------------------------------------------------------------- #
# Gate + fix loop
# --------------------------------------------------------------------------- #


@dataclass
class GateAttempt:
    attempt: int
    passed: bool
    total: int
    failures: list[dict[str, Any]] = field(default_factory=list)
    fixed_by: str | None = None
    started_at: str = ""
    finished_at: str = ""


@dataclass
class GateOutcome:
    target: str
    plan: str
    passed: bool
    total: int
    attempts: list[GateAttempt]
    final_failures: list[dict[str, Any]]
    started_at: str
    finished_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "plan": self.plan,
            "passed": self.passed,
            "total": self.total,
            "attempts": [
                {
                    "attempt": a.attempt,
                    "passed": a.passed,
                    "total": a.total,
                    "failures": a.failures,
                    "fixed_by": a.fixed_by,
                    "started_at": a.started_at,
                    "finished_at": a.finished_at,
                }
                for a in self.attempts
            ],
            "total_attempts": len(self.attempts),
            "final_failures": self.final_failures,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


async def qa_gate(
    target: str,
    plan: str = "brain",
    max_attempts: int = 3,
    fix_command: str | None = None,
    timeout: float = 15.0,
) -> GateOutcome:
    """Run the user-simulation suite; on failure run ``fix_command`` and retry.

    Bounded by ``max_attempts``. Returns the full attempt history so the loop
    is auditable. The gate only ever *tests*; the operator's ``fix_command`` is
    what changes the system between attempts.
    """
    steps = QA_PLANS.get(plan, brain_test_plan)()
    started = datetime.now(timezone.utc).isoformat()
    attempts: list[GateAttempt] = []
    final: QARunResult | None = None

    for i in range(1, max(1, max_attempts) + 1):
        result = await QASession(target, timeout=timeout).run(steps)
        final = result
        attempt = GateAttempt(
            attempt=i,
            passed=result.passed,
            total=result.total,
            failures=result.failures,
            started_at=result.started_at,
            finished_at=result.finished_at,
        )
        attempts.append(attempt)
        if result.passed:
            break
        if i < max(1, max_attempts) and fix_command:
            attempt.fixed_by = await _apply_fix(fix_command)

    assert final is not None
    return GateOutcome(
        target=target,
        plan=plan,
        passed=final.passed,
        total=final.total,
        attempts=attempts,
        final_failures=final.failures,
        started_at=started,
        finished_at=datetime.now(timezone.utc).isoformat(),
    )


async def _apply_fix(fix_command: str) -> str:
    """Run the operator's fix command; report exit status. Never raises."""

    def _run() -> str:
        try:
            proc = subprocess.run(
                fix_command, shell=True, capture_output=True, text=True, timeout=180
            )
            tail = (proc.stderr or proc.stdout or "").strip()[-200:]
            note = f"exit={proc.returncode}"
            if tail:
                note += f" | {tail}"
            return note
        except subprocess.TimeoutExpired:
            return "fix_command timed out"
        except Exception as e:  # noqa: BLE001
            return f"fix_error={type(e).__name__}"

    return await asyncio.to_thread(_run)


# --------------------------------------------------------------------------- #
# Durable record
# --------------------------------------------------------------------------- #


class QAGateRun(Record, Base):
    __tablename__ = "qa_gate_runs"

    org_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("organizations.id"), index=True)
    target: Mapped[str] = mapped_column(Text)
    plan: Mapped[str] = mapped_column(String(64), default="brain")
    passed: Mapped[bool] = mapped_column(Boolean)
    total: Mapped[int] = mapped_column(Integer)
    attempts_json: Mapped[list] = mapped_column(JSONB, default=list)
    final_failures_json: Mapped[list] = mapped_column(JSONB, default=list)
    started_at: Mapped[str] = mapped_column(Text)
    finished_at: Mapped[str] = mapped_column(Text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "org_id": str(self.org_id),
            "target": self.target,
            "plan": self.plan,
            "passed": self.passed,
            "total": self.total,
            "attempts": self.attempts_json or [],
            "final_failures": self.final_failures_json or [],
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def store_gate_run(db: Session, org_id, outcome: GateOutcome) -> QAGateRun:
    row = QAGateRun(
        org_id=org_id,
        target=outcome.target,
        plan=outcome.plan,
        passed=outcome.passed,
        total=outcome.total,
        attempts_json=[
            {
                "attempt": a.attempt,
                "passed": a.passed,
                "total": a.total,
                "failures": a.failures,
                "fixed_by": a.fixed_by,
                "started_at": a.started_at,
                "finished_at": a.finished_at,
            }
            for a in outcome.attempts
        ],
        final_failures_json=outcome.final_failures,
        started_at=outcome.started_at,
        finished_at=outcome.finished_at,
    )
    db.add(row)
    db.flush()
    return row


def latest_gate_run(db: Session, org_id, target: str) -> QAGateRun | None:
    return db.scalar(
        select(QAGateRun)
        .where(QAGateRun.org_id == org_id, QAGateRun.target == target)
        .order_by(QAGateRun.created_at.desc())
        .limit(1)
    )


def recent_gate_runs(db: Session, org_id, limit: int = 50) -> list[QAGateRun]:
    return list(
        db.scalars(
            select(QAGateRun)
            .where(QAGateRun.org_id == org_id)
            .order_by(QAGateRun.created_at.desc())
            .limit(limit)
        )
    )
