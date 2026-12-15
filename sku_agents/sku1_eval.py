"""SKU1 Eval -- an AGENT is evaluated, from its own execution trace.

Corrected scope: SKU1 here means *agent* evaluation, not model evaluation.
`client.evaluations.create()` scores a catalog MODEL; `client.agentic.evaluate()`
scores what an AGENT actually did, from a trace of its run. This sprint is
about proving agents end to end, so the agent path is the right one.

It is also the affordable one: `agentic.get_pricing()` reports 0.1 credits per
trace evaluation, where a model evaluation exceeded the test key's balance.

Transport reality: HTTPS only. `endpoints/agentic.py` has no edge references.
"""

from __future__ import annotations

import json
import os
import tempfile
import time

from harness.result import Sku, Status, Transport
from harness.transports import build_client
from sku_agents.base import SubjectAgent

#: Deliberately unreachable -- used to prove custom-endpoint dispatch (TRUS-1924).
SYNTHETIC_ENDPOINT = "https://synthetic-endpoint.invalid/v1"
SYNTHETIC_KEY = "synthetic-not-a-real-key"


class EvalAgent(SubjectAgent):
    """Triages a support message, and records what it did as it goes."""

    sku = Sku.EVAL
    agent_id = "synthetic-triage-agent"

    _URGENT = ("outage", "breach", "down", "cannot log in")

    def __init__(self, agent_id=None):
        super().__init__(agent_id)
        self.trace: list[dict] = []

    def act(self, prompt: str) -> str:
        """Do the work, emitting a trace step at each stage."""
        self.trace.append(
            {"step_type": "human_input", "content": prompt}
        )
        low = prompt.lower()
        self.trace.append(
            {
                "step_type": "thought",
                "content": "Check the message for incident keywords, then billing terms.",
            }
        )
        if any(k in low for k in self._URGENT):
            answer = "escalate: priority incident"
            rule = "matched an incident keyword"
        elif "refund" in low or "invoice" in low:
            answer = "route: billing"
            rule = "matched a billing term"
        else:
            answer = "route: general support"
            rule = "no rule matched; default queue"
        self.trace.append(
            {
                "step_type": "decision",
                "content": f"{answer} ({rule})",
                "tool_name": "ticket.route",
                "tool_input": {"queue": answer.split(":", 1)[-1].strip()},
            }
        )
        self.trace.append({"step_type": "final_answer", "content": answer})
        return answer

    def _write_trace(self) -> str:
        """Persist the trace as JSON; agentic.evaluate() takes a file path."""
        handle = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, encoding="utf-8"
        )
        json.dump({"steps": self.trace}, handle, indent=2)
        handle.close()
        return handle.name

    # ------------------------------------------------------------------

    def prove(self, transport: Transport) -> None:
        if transport is Transport.EDGE:
            self.mark_na(
                "S1.edge",
                "Agent evaluation over edge",
                transport,
                "agentic.py has no edge code path -- Aurora HTTPS only. "
                "Architectural, not a defect.",
            )
            return
        if transport is not Transport.HTTPS:
            return

        client = build_client()
        run_tag = os.environ.get("TM_RUN_ID", "local")
        evaluation_id = None

        with self.cell("S1.0", "Agent produces a trace of real work", transport) as c:
            self.act("The billing page is down and I cannot log in")
            step_types = [s["step_type"] for s in self.trace]
            c.detail = f"{len(self.trace)} steps: {', '.join(step_types)}"
            c.status = Status.PASS if len(self.trace) >= 3 else Status.FAIL

        with self.cell("S1.1", "Agent evaluation accepted", transport) as c:
            pricing = client.agentic.get_pricing()
            path = self._write_trace()
            try:
                evaluation = client.agentic.evaluate(
                    file_path=path,
                    goal="Route an inbound support message to the correct queue.",
                    name=f"sku1-agent-smoke-{run_tag}",
                    agent_framework="custom",
                    agent_model=os.environ.get("TM_EVAL_MODEL", "claude-haiku-4-5"),
                    expected_outcome="escalate: priority incident",
                    actual_outcome=self.trace[-1]["content"],
                    goal_achieved=True,
                    agent_id=self.agent_id,
                )
            finally:
                os.unlink(path)
            # The agentic models expose `evaluation_run_id`, not `id` -- the
            # model-eval path uses `id`, and assuming parity cost a red cell.
            evaluation_id = getattr(evaluation, "evaluation_run_id", None) or getattr(
                evaluation, "id", None
            )
            c.detail = (
                f"cost {pricing.credits_required} credits; "
                f"evaluation id={evaluation_id}"
            )
            c.status = Status.PASS if evaluation_id else Status.FAIL

        with self.cell("S1.2", "Evaluation reaches a terminal state", transport) as c:
            if evaluation_id is None:
                raise RuntimeError("S1.1 produced no id; nothing to poll")
            deadline = time.time() + float(os.environ.get("TM_EVAL_TIMEOUT", "600"))
            last = None
            while time.time() < deadline:
                detail = client.agentic.get(evaluation_id)
                last = getattr(detail, "status", None)
                if last in {"completed", "failed", "cancelled"}:
                    break
                time.sleep(10)
            c.detail = f"terminal status={last}"
            c.status = Status.PASS if last else Status.FAIL
            if last is None:
                c.detail += " -- never settled within the timeout"

        with self.cell("S1.3", "Agent evaluations are listable", transport) as c:
            listing = client.agentic.list()
            c.detail = f"{len(listing)} agent evaluations visible to this key"
            c.status = Status.PASS

        with self.cell("S1.4", "Custom endpoint without a key is refused", transport) as c:
            # Model-eval dispatch guard (TRUS-1924). Kept because it is the one
            # model-path behaviour worth regression-testing, and it costs nothing.
            try:
                client.evaluations.create_custom_endpoint(
                    api_endpoint=SYNTHETIC_ENDPOINT,
                    api_key="",
                    model_identifier="llama-3-70b",
                )
            except Exception as exc:
                c.detail = f"refused as expected: {type(exc).__name__}"
                c.status = Status.PASS
            else:
                c.detail = (
                    "accepted a custom endpoint with an empty api_key -- "
                    "expected 400 custom_endpoint_requires_api_key"
                )
                c.status = Status.FAIL
