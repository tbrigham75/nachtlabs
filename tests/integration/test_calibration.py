"""Defect-injection (calibration) tests proving the delivery gate actually bites.

The functional suite (tests/integration/test_workflows.py) proves the happy
path and a few rejection paths; this file injects specific defects into
realistic runs and asserts the gate refuses each one, plus controls proving
the gate is not so strict it rejects good work either.

Regression anchors this suite extends (thin re-assertions at the bottom):

- mission missing never queues a run:              tests/integration/test_workflows.py:82
- policy change after approval invalidates it:     tests/integration/test_workflows.py:89

Gate evidence: packages/core/src/nachtlabs/workflows/engine.py (plan verdict
branch engine.py:209, verification consumption engine.py:269-285, delivery
gate engine.py:298-330), packages/core/src/nachtlabs/execution/files.py:71
(scope_gate), packages/core/src/nachtlabs/workflows/policy.py:111
(``out_of_scope`` is a legal, distinct planner verdict).
"""

import json
import types
from uuid import UUID

import pytest
from sqlalchemy import select

from nachtlabs.database import session
from nachtlabs.errors import DomainError
from nachtlabs.factory_models import (
    Evidence,
    ExecutorJob,
    Run,
    RunApproval,
    RunEvent,
    WorkRequest,
)
from nachtlabs.execution.files import manifest, scope_gate
from nachtlabs.models import IntegrationConnection, ModelProfile
from nachtlabs.security import encrypt
from nachtlabs.workflows import engine as engine_module
from nachtlabs.workflows.engine import (
    consume_job,
    delivery_gate,
    enforce_approval,
    plan_work,
)
from nachtlabs.workflows.policy import Plan, VerifierFinding
from nachtlabs.workflows.state import approval_digest, store_evidence

pytestmark = pytest.mark.integration

# 64 hex chars: satisfies VerifierFinding.candidate / Run.candidate ^[a-f0-9]{40,64}$
CANDIDATE_A = "a" * 64
CANDIDATE_B = "b" * 64


# --- shared fixtures (mirrors tests/integration/test_workflows.py:12-45) ---


def governed(owner):
    project = owner.post(
        "/api/v1/projects",
        json={"name": "Governed", "slug": "governed"},
    ).json()
    base = "/api/v1/projects/" + project["id"] + "/governance"
    content = {
        "description": "The repository has a correct greeting.",
        "steps": "Read docs/greeting.md and confirm the greeting is correct.",
        "expected_outcomes": "A correct greeting exists in the repository.",
        "evidence_requirements": "Record the exact candidate.",
        "execution_type": "manual",
        "owner": "Fixture",
    }
    journey = owner.post(
        base + "/journey", json={"name": "Journey", "content": content}
    ).json()
    assert (
        owner.post(
            base + "/journey/" + journey["id"] + "/approve",
            json={"expected_version": 1},
        ).status_code
        == 200
    )
    mission = {
        key: "Synthetic calibration baseline"
        for key in [
            "purpose",
            "intended_users",
            "outcomes",
            "scope",
            "non_goals",
            "technical_constraints",
            "security_constraints",
            "escalation",
            "unacceptable_changes",
        ]
    }
    mission["required_journey_ids"] = [journey["id"]]
    document = owner.post(
        base + "/mission", json={"name": "Mission", "content": mission}
    ).json()
    assert (
        owner.post(
            base + "/mission/" + document["id"] + "/approve",
            json={"expected_version": 1},
        ).status_code
        == 200
    )
    return project


def intake(owner, project, key, **changes):
    body = {
        "project_id": project["id"],
        "title": "Write the greeting document",
        "description": "Create docs/greeting.md with a correct greeting.",
        "acceptance_criteria": ["A correct greeting exists"],
        **changes,
    }
    return owner.post(
        "/api/v1/work-requests", json=body, headers={"Idempotency-Key": key}
    )


def finding(candidate, verdict, criteria):
    """Serialize a VerifierFinding exactly as a real verifier result carries it."""
    return VerifierFinding(
        verdict=verdict,
        summary="Synthetic verifier finding",
        criteria=criteria,
        confidence=0.9,
        candidate=candidate,
    ).model_dump(mode="json")


def inject_job(db, run, stage, result):
    """Record a completed executor job the way executor.report would (encrypted)."""
    job = ExecutorJob(
        run_id=run.id,
        stage=stage,
        attempt=run.attempt,
        specification={"stage": stage},
        spec_hash="0" * 64,
    )
    db.add(job)
    db.flush()
    job.state = "succeeded"
    job.result = encrypt(result, f"executor:{job.id}")
    return job


# --- scenario 1: non-pass verifier verdict must not be deliverable ---


def test_non_pass_verdict_routes_to_human_review_and_blocks_delivery(owner):
    project = governed(owner)
    value = intake(owner, project, key="calib-verdict-needs-rework").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        work = db.get(WorkRequest, run.request_id)
        assert run.candidate is None
        run.candidate = CANDIDATE_A
        run.state = "executor_wait"
        # Every other required check for this exact candidate passes…
        store_evidence(db, run, "secret-scan", "check", "passed", {"clean": True}, "executor")
        store_evidence(
            db, run, run.snapshot["journeys"][0]["id"], "journey", "passed", {"ok": True}, "executor"
        )
        # …but the independent verifier says the candidate fails its criterion.
        inject_job(
            db,
            run,
            "verification",
            {"finding": finding(CANDIDATE_A, "needs_rework", {"1": False})},
        )
        db.commit()
        consume_job(db, run, work)
        db.commit()
        assert run.state == "human_review"
        assert run.stage == "verification"
        assert run.delivery == {}
        verdict_evidence = db.scalar(
            select(Evidence).where(
                Evidence.run_id == run.id,
                Evidence.name == "independent-verifier",
            )
        )
        assert verdict_evidence is not None and verdict_evidence.status == "blocked"
        # All other required evidence is present and passing; the failing
        # verdict alone must keep this candidate out of delivery.
        with pytest.raises(DomainError) as exc:
            delivery_gate(db, run)
        assert exc.value.code == "verifier_required"


def test_delivery_gate_accepts_fully_verified_candidate(owner):
    """Control: the same machine rejects bad verdicts and accepts passing ones."""
    project = governed(owner)
    value = intake(owner, project, key="calib-verdict-pass").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        work = db.get(WorkRequest, run.request_id)
        run.candidate = CANDIDATE_A
        run.state = "executor_wait"
        store_evidence(db, run, "secret-scan", "check", "passed", {"clean": True}, "executor")
        store_evidence(
            db, run, run.snapshot["journeys"][0]["id"], "journey", "passed", {"ok": True}, "executor"
        )
        inject_job(
            db,
            run,
            "verification",
            {"finding": finding(CANDIDATE_A, "pass", {"1": True})},
        )
        db.commit()
        consume_job(db, run, work)
        db.commit()
        assert run.state == "queued"
        assert run.stage == "delivery"
        delivery_gate(db, run)  # must not raise: evidence + passing verifier
        # …and a successful delivery job completes the run.
        inject_job(db, run, "delivery", {"branch": "calib-delivery", "pr": 1})
        db.commit()
        consume_job(db, run, work)
        db.commit()
        assert run.state == "completed"
        assert run.delivery["pr"] == 1


# --- scenario 2: candidate must be immutable between verification and delivery ---


def test_candidate_change_after_verification_blocks_delivery(owner):
    project = governed(owner)
    value = intake(owner, project, key="calib-candidate-mutated").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        work = db.get(WorkRequest, run.request_id)
        run.candidate = CANDIDATE_A
        run.state = "executor_wait"
        store_evidence(db, run, "secret-scan", "check", "passed", {"clean": True}, "executor")
        store_evidence(
            db, run, run.snapshot["journeys"][0]["id"], "journey", "passed", {"ok": True}, "executor"
        )
        inject_job(
            db,
            run,
            "verification",
            {"finding": finding(CANDIDATE_A, "pass", {"1": True})},
        )
        db.commit()
        consume_job(db, run, work)
        assert run.state == "queued"
        # The implementation changed after the verifier signed off: the
        # evidence no longer refers to this candidate.
        run.candidate = CANDIDATE_B
        db.commit()
        with pytest.raises(DomainError) as exc:
            delivery_gate(db, run)
        assert exc.value.code == "evidence_missing"
        assert run.state != "completed"
        assert run.delivery == {}


def test_verifier_finding_about_a_different_candidate_is_rejected(owner):
    project = governed(owner)
    value = intake(owner, project, key="calib-candidate-stale-finding").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        work = db.get(WorkRequest, run.request_id)
        # The candidate moved while the verifier was still working on the old one.
        run.candidate = CANDIDATE_B
        run.state = "executor_wait"
        inject_job(
            db,
            run,
            "verification",
            {"finding": finding(CANDIDATE_A, "pass", {"1": True})},
        )
        db.commit()
        raised = None
        try:
            consume_job(db, run, work)
        except DomainError as exc:
            raised = exc
        assert raised is not None and raised.code == "candidate_changed"
        assert run.state == "executor_wait"  # unchanged by the stale result
        assert run.delivery == {}
        # …and the stale finding never became delivery evidence.
        assert (
            db.scalar(select(Evidence).where(Evidence.run_id == run.id, Evidence.name == "independent-verifier"))
            is None
        )


# --- scenario 3: out_of_scope planner verdict must stop the auto pipeline ---


class _FakeChat:
    """Duck-typed OllamaAdapter.chat: a fixed, schema-valid plan, no network."""

    def __init__(self, payload):
        self._payload = payload

    def chat(self, model, messages, temperature):
        return types.SimpleNamespace(
            text=json.dumps(self._payload),
            model="fake-plan-1",
            input_tokens=10,
            output_tokens=10,
            duration_ns=1_000,
        )


def _plan_payload(journey_id, alignment):
    return {
        "summary": "Write the greeting document",
        "steps": ["Draft docs/greeting.md"],
        "affected_files": ["docs/greeting.md"],
        "test_strategy": ["Run the docs linter and inspect the rendered file"],
        "criteria_mapping": {"A correct greeting exists": [journey_id]},
        "mission_alignment": alignment,
        "mission_reason": "Synthetic alignment assessment",
    }


def _seed_planner(db, org_id, payload, run, monkeypatch):
    connection = IntegrationConnection(
        org_id=org_id,
        name="planner-link",
        provider="ollama",
        base_url="http://127.0.0.1:11434",
        pinned_addresses=["127.0.0.1"],
        allow_private=True,
        allow_http=True,
        timeout_seconds=30,
    )
    db.add(connection)
    db.flush()
    profile = ModelProfile(
        org_id=org_id,
        connection_id=connection.id,
        name="planner",
        model="fake-plan-1",
        temperature=0.1,
        role="planning",
    )
    db.add(profile)
    db.flush()
    policy = {**run.snapshot["policy"], "planning_profile_id": str(profile.id)}
    run.snapshot = {**run.snapshot, "policy": policy}
    monkeypatch.setattr(engine_module, "OllamaAdapter", lambda transport: _FakeChat(payload))
    monkeypatch.setenv("NACHTLABS_INTEGRATION_NETWORK_ENABLED", "true")
    from nachtlabs.settings import get_settings

    get_settings.cache_clear()


def test_out_of_scope_plan_land_in_human_review_and_cannot_deliver(owner, monkeypatch):
    project = governed(owner)
    value = intake(owner, project, key="calib-plan-out-of-scope").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        work = db.get(WorkRequest, run.request_id)
        journey = run.snapshot["journeys"][0]["id"]
        # The discovery stage normally precedes planning; supply its output so
        # plan_work takes the planning branch (engine.py:151-153).
        run.snapshot = {**run.snapshot, "discovery": {"head": "synthetic"}}
        _seed_planner(db, work.org_id, _plan_payload(journey, "out_of_scope"), run, monkeypatch)
        db.commit()
        plan_work(db, run, work)
        db.commit()
        assert run.state == "human_review"
        assert run.stage == "planning"
        # No approval digest was ever minted for this plan.
        assert run.plan_digest is None
        assert run.candidate is None
        assert run.delivery == {}
        # The run is frozen with the explicit review event, and the request
        # mirrors it.
        review_event = db.scalar(
            select(RunEvent).where(
                RunEvent.run_id == run.id,
                RunEvent.category == "mission.review_required",
            )
        )
        assert review_event is not None and review_event.details["assessment"] == "out_of_scope"
        assert db.get(WorkRequest, work.id).status == "human_review"
        # Neither delivery gate nor approval can move it forward.
        with pytest.raises(DomainError) as exc:
            delivery_gate(db, run)
        assert exc.value.code == "candidate_required"
        with pytest.raises(DomainError) as exc:
            enforce_approval(db, run)
        assert exc.value.code == "approval_expired_or_stale"
        assert db.scalar(select(RunApproval)) is None


def test_aligned_plan_is_eligible_for_approval(owner, monkeypatch):
    """Control: the out_of_scope branch must be what stops the run above.

    With the identical pipeline and an 'aligned' verdict, the run does reach
    approval-eligible state (engine.py:209-215) — proving the test harness
    exercises the planner path and the branch discriminates.
    """
    project = governed(owner)
    value = intake(owner, project, key="calib-plan-aligned").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        work = db.get(WorkRequest, run.request_id)
        journey = run.snapshot["journeys"][0]["id"]
        run.snapshot = {**run.snapshot, "discovery": {"head": "synthetic"}}
        _seed_planner(db, work.org_id, _plan_payload(journey, "aligned"), run, monkeypatch)
        db.commit()
        plan_work(db, run, work)
        db.commit()
        assert run.state == "awaiting_approval"
        assert run.plan["mission_alignment"] == "aligned"
        assert run.plan_digest == approval_digest(run)
        assert run.candidate is None
        assert run.delivery == {}


def test_policy_schema_treats_out_of_scope_as_distinct_verdict():
    """policy.py:111 — out_of_scope must be legal, and nonsense still rejected."""
    base = {
        "summary": "s",
        "steps": ["one"],
        "affected_files": ["docs/a.md"],
        "test_strategy": ["one"],
        "criteria_mapping": {"1": ["greeting"]},
        "journey_ids": ["greeting"],
        "mission_alignment": "out_of_scope",
        "mission_reason": "outside the mission",
    }
    assert Plan.model_validate(base).mission_alignment == "out_of_scope"
    base["mission_alignment"] = "banana"
    with pytest.raises(ValueError):
        Plan.model_validate(base)


# --- scenario 4: allowed_paths enforcement in the file/patch validator ---

SCOPE_POLICY = {"allowed_paths": ["docs/"], "max_changed_files": 20}


def _seed_tree(root):
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "hello.md").write_text("hello v1")
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.js").write_text("v1")
    (root / "AGENTS.md").write_text("v1")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yaml").write_text("v1")
    return manifest(root, 1_048_576)


def test_scope_gate_accepts_changes_within_allowed_paths(tmp_path):
    before = _seed_tree(tmp_path)
    (tmp_path / "docs" / "hello.md").write_text("hello v2")
    (tmp_path / "docs" / "guide.md").write_text("new")
    after = manifest(tmp_path, 1_048_576)
    changed = scope_gate(before, after, SCOPE_POLICY)
    assert changed == ["docs/guide.md", "docs/hello.md"]


def test_scope_gate_rejects_change_outside_allowed_paths(tmp_path):
    before = _seed_tree(tmp_path)
    (tmp_path / "src" / "app.js").write_text("hacked v2")  # outside docs/
    after = manifest(tmp_path, 1_048_576)
    with pytest.raises(DomainError) as exc:
        scope_gate(before, after, SCOPE_POLICY)
    assert exc.value.code == "scope_violation"


def test_scope_gate_rejects_new_file_outside_allowed_paths(tmp_path):
    before = _seed_tree(tmp_path)
    (tmp_path / "newlib.py").write_text("print('hi')")
    after = manifest(tmp_path, 1_048_576)
    with pytest.raises(DomainError) as exc:
        scope_gate(before, after, SCOPE_POLICY)
    assert exc.value.code == "scope_violation"


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("AGENTS.md", "protected_path"),
        (".github/workflows/ci.yaml", "protected_path"),
        (".env", "scope_violation"),
    ],
)
def test_scope_gate_rejects_protected_paths(tmp_path, path, code):
    before = _seed_tree(tmp_path)
    (tmp_path / path).write_text("tampered v2")
    after = manifest(tmp_path, 1_048_576)
    with pytest.raises(DomainError) as exc:
        scope_gate(before, after, SCOPE_POLICY)
    assert exc.value.code == code


def test_scope_gate_enforces_change_budget(tmp_path):
    before = _seed_tree(tmp_path)
    (tmp_path / "docs" / "hello.md").write_text("hello v2")
    (tmp_path / "docs" / "guide.md").write_text("new")
    (tmp_path / "docs" / "more.md").write_text("more")
    after = manifest(tmp_path, 1_048_576)
    with pytest.raises(DomainError) as exc:
        scope_gate(before, after, {"allowed_paths": ["docs/"], "max_changed_files": 2})
    assert exc.value.code == "change_budget"


# --- scenario 5: regression anchors (mirrored from test_workflows.py) ---


def test_anchor_missing_mission_never_queues(owner):
    """Anchor: tests/integration/test_workflows.py:82 (mission gate at intake)."""
    project = owner.post(
        "/api/v1/projects",
        json={"name": "No baseline", "slug": "missing"},
    ).json()
    assert intake(owner, project, key="calib-anchor-mission").status_code == 409
    with session() as db:
        assert db.scalar(select(Run)) is None


def test_anchor_policy_change_after_approval_invalidates(owner):
    """Anchor: tests/integration/test_workflows.py:89 (stale_governance)."""
    project = governed(owner)
    value = intake(owner, project, key="calib-anchor-policy").json()["run"]
    with session() as db:
        run = db.get(Run, UUID(value["id"]))
        run.plan = {"origin": "calibration", "summary": "A reviewed fixture"}
        run.plan_digest = approval_digest(run)
        run.state = "awaiting_approval"
        digest = run.plan_digest
        db.commit()
    response = owner.put(
        f"/api/v1/projects/{project['id']}/execution-policy",
        json={
            "expected_version": 0,
            "configuration": {"allowed_paths": ["docs/", "src/"]},
        },
    )
    assert response.status_code == 200
    response = owner.post(
        f"/api/v1/runs/{value['id']}/approval",
        json={
            "expected_version": value["version"],
            "digest": digest,
            "decision": "approve",
            "reason": "Reviewed",
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stale_governance"
    with session() as db:
        assert db.scalar(select(RunApproval)) is None
