"""SKU2 Monitor -- a research agent whose work is traced and exported to OTel.

This is the `eval-engine -> OTel` half of the sprint goal. `auto_init()` is
written to swallow its own errors, so "no exception" proves nothing: the test
asserts on the returned instrumentor list instead.

Transport reality: HTTPS only. `endpoints/agentic.py` has no edge path.
"""

from __future__ import annotations

import os
import time

from harness.result import Sku, Status, Transport
from harness.transports import api_key, base_url, build_client
from sku_agents.base import SubjectAgent

SERVICE_NAME = "sku2-monitor-smoke"


class MonitorAgent(SubjectAgent):
    """Answers from a tiny fixed corpus, emitting a span per lookup."""

    sku = Sku.MONITOR
    agent_id = "synthetic-research-agent"

    _CORPUS = {
        "retention": "Telemetry traces are buffered for 7 days.",
        "isolation": "Evaluation content is scoped per organization.",
    }

    def act(self, prompt: str) -> str:
        for key, answer in self._CORPUS.items():
            if key in prompt.lower():
                return answer
        return "no answer in corpus"

    # ------------------------------------------------------------------

    def prove(self, transport: Transport) -> None:
        if transport is Transport.EDGE:
            self.mark_na(
                "S2.edge",
                "Monitor over edge",
                transport,
                "agentic.py has no edge code path -- Aurora HTTPS only.",
            )
            return
        if transport is not Transport.HTTPS:
            return

        with self.cell("S2.1", "auto_init() enables instrumentors", transport) as c:
            from trustmodel.telemetry.auto_init import auto_init

            enabled = auto_init(
                api_key=api_key(),
                agent_id=self.agent_id,
                domain="general",
                service_name=SERVICE_NAME,
                environment="staging",
                base_url=base_url(),
            )
            c.detail = f"instrumentors={enabled}"
            # An empty list means nothing was instrumented. auto_init never
            # raises, so this assertion is the only thing that catches it.
            c.status = Status.PASS if enabled else Status.FAIL
            if not enabled:
                c.detail += " -- empty list: nothing instrumented"

        with self.cell("S2.2", "Agent makes an instrumented LLM call", transport) as c:
            # A dict lookup produces no span. The instrumentors hook LLM
            # client libraries, so the agent has to actually call one or
            # there is nothing for SKU2 to carry -- this test used to pass
            # while proving nothing.
            import sys

            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples"))
            from _llm import PROVIDER, ask_llm

            if PROVIDER == "offline":
                raise NotImplementedError(
                    "No LLM provider configured, so no span can be produced. "
                    "Set one of the provider blocks in .env -- see .env.example."
                )
            reply = ask_llm(
                system="Answer in one short sentence.",
                user="What is an agent trace?",
                max_tokens=60,
            )
            c.detail = f"provider={PROVIDER}, reply={reply[:60]!r}"
            c.status = Status.PASS if reply else Status.FAIL

        with self.cell("S2.3", "Agentic surface reachable", transport) as c:
            client = build_client()
            pricing = client.agentic.get_pricing()
            listing = client.agentic.list()
            c.detail = f"pricing ok; {len(listing)} agentic evaluations visible"
            c.status = Status.PASS

        # Server-side receipt cannot be asserted from here without a console
        # or gateway query. Record it as an explicit hand-off rather than
        # letting a green client-side result imply the span landed.
        with self.cell("S2.4", "Span received server-side", transport) as c:
            # GET /api/v1/agentic/otel-agents/ lists agents the gateway has
            # actually received telemetry from. This is the only assertion
            # that proves the pipeline, rather than proving the client tried.
            import json
            import urllib.request

            base = base_url().rstrip("/")
            headers = {"Authorization": f"Bearer {api_key()}"}
            org = os.environ.get("TRUSTMODEL_ORGANIZATION_ID")
            if org:
                headers["X-Organization-ID"] = org

            seen = []
            deadline = time.time() + float(os.environ.get("TM_SPAN_TIMEOUT", "120"))
            while time.time() < deadline:
                request = urllib.request.Request(
                    f"{base}/api/v1/agentic/otel-agents/", headers=headers
                )
                with urllib.request.urlopen(request, timeout=90) as response:
                    payload = json.loads(response.read())
                rows = payload if isinstance(payload, list) else payload.get("results", [])
                seen = [r.get("agent_id") for r in rows if isinstance(r, dict)]
                if self.agent_id in seen:
                    break
                time.sleep(10)

            if self.agent_id in seen:
                c.detail = f"{self.agent_id} visible server-side (agents seen: {len(seen)})"
                c.status = Status.PASS
            else:
                c.detail = (
                    f"{self.agent_id} not visible after the timeout; "
                    f"agents seen: {seen}"
                )
                c.status = Status.FAIL
