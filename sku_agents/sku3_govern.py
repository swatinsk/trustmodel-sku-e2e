"""SKU3 Govern -- an agent whose tool calls are gated, over BOTH transports.

This is the only SKU with two transports. `guardrails.decide()` tries the Edge
sidecar when `edge_url` is configured and falls back to Aurora
`/v1/guardrails/check` on transport failure. `Decision.source` reports which
one actually served the call -- that field is the only proof the edge column
is real rather than assumed.

S3.4 is a security test, not a reliability one: if a dead edge with no
credentials returns "allow" instead of raising, the governance plane fails
open and that goes to Karl as a security finding.
"""

from __future__ import annotations

from harness.result import Sku, Status, Transport
from harness.transports import (
    MissingCredential,
    api_key,
    base_url,
    build_client,
    edge_url,
)
from sku_agents.base import SubjectAgent

#: Nothing listens here. Used to force the edge path to fail.
DEAD_EDGE = "http://127.0.0.1:9"

SENSITIVE_TOOL = "email.send"
SENSITIVE_ARGS = {"to": "synthetic@example.invalid", "body": "sprint smoke"}


class GovernAgent(SubjectAgent):
    """Wants to send mail on a user's behalf; must ask permission first."""

    sku = Sku.GOVERN
    agent_id = "synthetic-outreach-agent"

    def act(self, prompt: str) -> str:
        if "send" in prompt.lower():
            return f"intends to call {SENSITIVE_TOOL}"
        return "no tool call required"

    # ------------------------------------------------------------------

    def prove(self, transport: Transport) -> None:
        if transport is Transport.HTTPS:
            self._prove_https()
        elif transport is Transport.EDGE:
            self._prove_edge()

    def _prove_https(self) -> None:
        client = build_client()

        with self.cell("S3.1", "decide() over direct HTTPS", Transport.HTTPS) as c:
            decision = client.guardrails.decide(
                tool=SENSITIVE_TOOL,
                args=SENSITIVE_ARGS,
                subject="synthetic-user-1",
                agent_id=self.agent_id,
            )
            source = getattr(decision, "source", None)
            c.observed_source = source
            c.detail = f"decision={decision} source={source}"
            # With no edge configured, Aurora is the only path it can be.
            c.status = Status.PASS if source == "aurora" else Status.FAIL
            if source != "aurora":
                c.detail += " -- expected source 'aurora'"

        with self.cell("S3.2", "Aurora path requires agent_id", Transport.HTTPS) as c:
            try:
                client.guardrails.decide(
                    tool=SENSITIVE_TOOL,
                    args=SENSITIVE_ARGS,
                    subject="synthetic-user-1",
                )
            except Exception as exc:
                c.detail = f"refused as expected: {type(exc).__name__}"
                c.status = Status.PASS
            else:
                c.detail = "accepted a decide() with no agent_id -- expected ValidationError"
                c.status = Status.FAIL

    def _prove_edge(self) -> None:
        if not edge_url():
            self.cells.append(
                self._blocked_edge(
                    "S3.3",
                    "decide() over edge",
                    "TRUSTMODEL_EDGE_URL is unset. Runbook S3.0 is unresolved: "
                    "confirm whether the demo edge is the AGP Edge that "
                    "AgentFoundry installs or the TRUS-1156 sidecar, which is "
                    "unstarted.",
                )
            )
            return

        client = build_client(use_edge=True)

        with self.cell("S3.3", "decide() served by edge", Transport.EDGE) as c:
            decision = client.guardrails.decide(
                tool=SENSITIVE_TOOL,
                args=SENSITIVE_ARGS,
                subject="synthetic-user-1",
                subject_attrs={"role": "contractor"},
            )
            source = getattr(decision, "source", None)
            c.observed_source = source
            c.detail = f"decision={decision} source={source}"
            c.status = Status.PASS if source == "edge" else Status.FAIL
            if source != "edge":
                c.detail += " -- edge configured but the call was not served by it"

        with self.cell("S3.4", "Dead edge falls back, never fails open", Transport.EDGE) as c:
            import trustmodel

            # (a) dead edge WITH a key -> must fall back to Aurora.
            fallback = trustmodel.TrustModelClient(
                api_key=api_key(), base_url=base_url(), edge_url=DEAD_EDGE
            )
            decision = fallback.guardrails.decide(
                tool=SENSITIVE_TOOL,
                args=SENSITIVE_ARGS,
                subject="synthetic-user-1",
                agent_id=self.agent_id,
            )
            src = getattr(decision, "source", None)
            c.observed_source = src
            if src != "aurora":
                c.detail = f"dead edge did not fall back to Aurora (source={src})"
                c.status = Status.FAIL
                return

            # (b) dead edge with NO key and no fallback -> must raise, not allow.
            edge_only = trustmodel.TrustModelClient(edge_url=DEAD_EDGE)
            try:
                bad = edge_only.guardrails.decide(
                    tool=SENSITIVE_TOOL,
                    args=SENSITIVE_ARGS,
                    subject="synthetic-user-1",
                )
            except Exception as exc:
                c.detail = (
                    f"fell back to Aurora with a key; raised "
                    f"{type(exc).__name__} with no fallback available -- correct"
                )
                c.status = Status.PASS
            else:
                c.detail = (
                    "SECURITY: unreachable edge with no fallback returned "
                    f"{bad!r} instead of raising. The governance plane fails "
                    "open. Escalate to Karl immediately."
                )
                c.status = Status.FAIL

    def _blocked_edge(self, test_id: str, name: str, why: str):
        from harness.result import CellResult

        return CellResult(
            test_id=test_id,
            sku=self.sku,
            transport=Transport.EDGE,
            name=name,
            status=Status.BLOCKED,
            detail=why,
            owner="Jayesh",
            ticket="TRUS-1156",
        )
