"""QA routes: /api/v1/qa/* — run tests, run the build gate, list results, config.

* ``POST /qa/run``       — run a test plan once, return the verdict (transient).
* ``POST /qa/gate``      — run the gate: test -> fix -> re-test, bounded.
* ``GET  /qa/results``   — durable gate history (newest first).
* ``GET  /qa/results/{id}`` — a specific gate run.
* ``GET  /qa/config``    — this org's build-gate configuration (ADR 0008).
* ``PUT  /qa/config``    — set/enable the build gate: target URL, plan, attempts.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from nachtlabs.errors import require
from nachtlabs.qa import latest_gate_run, qa_gate, recent_gate_runs, store_gate_run

from nachtlabs_api.dependencies import Actor, DB, recent

router = APIRouter(tags=["qa"])


class QARunRequest(BaseModel):
    target: str = Field(min_length=4, max_length=500)
    plan: Literal["brain", "generic"] = "brain"


class QAGateRequest(BaseModel):
    target: str = Field(min_length=4, max_length=500)
    plan: Literal["brain", "generic"] = "brain"
    max_attempts: int = Field(default=3, ge=1, le=10)
    # Operator-supplied command run between attempts (the "fix" step). Optional:
    # without it the gate tests once per attempt with no change in between.
    fix_command: str | None = Field(default=None, max_length=2000)
    timeout: float = Field(default=15.0, ge=1.0, le=120.0)


class QAConfigInput(BaseModel):
    target_url: str = Field(min_length=8, max_length=500, pattern=r"^https?://")
    plan: Literal["brain", "generic"] = "generic"
    max_attempts: int = Field(default=3, ge=1, le=10)
    enabled: bool = False


@router.post("/qa/run")
async def run_qa(req: QARunRequest, actor: Actor) -> dict[str, Any]:
    """Run a QA test plan against a target URL and return the result."""
    from nachtlabs.qa import QASession, QA_PLANS

    steps = QA_PLANS.get(req.plan, QA_PLANS["brain"])()
    result = await QASession(req.target, timeout=15.0).run(steps)
    return result.__dict__


@router.post("/qa/gate")
async def run_gate(req: QAGateRequest, actor: Actor, db: DB) -> dict[str, Any]:
    """Run the build gate: test, apply the operator's fix, re-test (bounded).

    This is the step a build must pass before it is reported complete. The
    outcome is stored durably so the red -> fix -> green loop is auditable and
    survives restarts.
    """
    actor.scope("runs:read")
    outcome = await qa_gate(
        target=req.target,
        plan=req.plan,
        max_attempts=req.max_attempts,
        fix_command=req.fix_command,
        timeout=req.timeout,
    )
    row = store_gate_run(db, actor.org_id, outcome)
    body = outcome.to_dict()
    body["id"] = str(row.id)
    body["verdict"] = "GATE-PASS" if outcome.passed else "GATE-FAIL"
    return body


@router.get("/qa/results")
async def list_qa_results(actor: Actor, db: DB) -> dict[str, Any]:
    """Durable gate history (newest first)."""
    items = [r.to_dict() for r in recent_gate_runs(db, actor.org_id, limit=50)]
    return {"results": items, "count": len(items)}


@router.get("/qa/results/latest")
async def latest_qa_result(target: str, actor: Actor, db: DB) -> dict[str, Any]:
    """Most recent gate verdict for a target."""
    row = latest_gate_run(db, actor.org_id, target)
    require(row is not None, 404, "not_found", "No gate run for that target")
    assert row is not None
    body = row.to_dict()
    body["verdict"] = "GATE-PASS" if row.passed else "GATE-FAIL"
    return body


@router.get("/qa/results/{result_id}")
async def get_qa_result(result_id: str, actor: Actor, db: DB) -> dict[str, Any]:
    """A specific gate run by id."""
    from uuid import UUID

    from sqlalchemy import select

    from nachtlabs.qa import QAGateRun

    row = db.scalar(
        select(QAGateRun).where(QAGateRun.id == UUID(result_id))
    )
    require(row is not None, 404, "not_found", "QA gate run not found")
    assert row is not None
    body = row.to_dict()
    body["verdict"] = "GATE-PASS" if row.passed else "GATE-FAIL"
    return body


def _config_view(row: Any | None) -> dict[str, Any]:
    if row is None:
        return {"configured": False, "target_url": None, "plan": None, "max_attempts": None, "enabled": False}
    return {
        "configured": True,
        "target_url": row.target_url,
        "plan": row.plan,
        "max_attempts": row.max_attempts,
        "enabled": row.enabled,
    }


@router.get("/qa/config")
async def qa_config_get(db: DB, actor: Actor) -> dict[str, Any]:
    """This org's build-gate configuration (ADR 0008)."""
    actor.scope("runs:read")
    from nachtlabs.factory_models import OrgQAGate

    return _config_view(db.get(OrgQAGate, actor.org_id))


@router.put("/qa/config")
async def qa_config_put(body: QAConfigInput, db: DB, actor: Actor) -> dict[str, Any]:
    """Set the build gate: target URL, plan, attempts, and enable it.

    Once enabled, every run tests against this target during validation and
    cannot be reported built until the gate is green (ADR 0008)."""
    recent(actor)
    from nachtlabs.factory_models import OrgQAGate

    row = db.get(OrgQAGate, actor.org_id)
    if row is None:
        row = OrgQAGate(org_id=actor.org_id)
        db.add(row)
    row.target_url = body.target_url
    row.plan = body.plan
    row.max_attempts = body.max_attempts
    row.enabled = body.enabled
    db.flush()
    return _config_view(row)
