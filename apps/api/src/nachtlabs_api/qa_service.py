"""QA service — thin re-export of the core QA engine.

The engine lives in ``nachtlabs.qa`` (core) so the API, the workflow engine,
and any future CLI all share one implementation. Import from there directly
for new code; this module exists so existing ``from nachtlabs_api.qa_service
import ...`` keeps working.
"""

from __future__ import annotations

from nachtlabs.qa import (  # noqa: F401
    GateAttempt,
    GateOutcome,
    QARunResult,
    QASession,
    QAStep,
    QA_PLANS,
    brain_test_plan,
    generic_test_plan,
    latest_gate_run,
    qa_gate,
    recent_gate_runs,
    store_gate_run,
)

__all__ = [
    "GateAttempt",
    "GateOutcome",
    "QARunResult",
    "QASession",
    "QAStep",
    "QA_PLANS",
    "brain_test_plan",
    "generic_test_plan",
    "latest_gate_run",
    "qa_gate",
    "recent_gate_runs",
    "store_gate_run",
]
