"""SKU4 AgentCert -- the agent gets a verifiable certificate.

The public endpoint is `GET /v1/verify/<agent>/`. Note the trailing segment:
probing `/v1/verify` alone returns 404 and looks like an outage. It is not.

The SDK maps a missing cert (404) to a value -- `found=False` -- rather than
raising, so "no cert" is a value check, not an exception path. S4.2 pins that,
because a future refactor that lets the 404 escape would break every caller
that treats absence as normal.

Transport reality: HTTPS only. `endpoints/agentcert.py` has no edge path.

All identities and certificates exercised here are synthetic.
"""

from __future__ import annotations

import os

from harness.result import Sku, Status, Transport
from harness.transports import base_url, build_client
from sku_agents.base import SubjectAgent

UNKNOWN_AGENT = "synthetic-agent-that-does-not-exist"


class AgentCertAgent(SubjectAgent):
    """An agent that presents a certificate when challenged."""

    sku = Sku.AGENTCERT
    agent_id = "synthetic-certified-agent"

    def act(self, prompt: str) -> str:
        if "credential" in prompt.lower() or "cert" in prompt.lower():
            return f"presents AgentCert for {self.agent_id}"
        return "no credential requested"

    # ------------------------------------------------------------------

    def prove(self, transport: Transport) -> None:
        if transport is Transport.EDGE:
            self.mark_na(
                "S4.edge",
                "AgentCert over edge",
                transport,
                "agentcert.py has no edge code path -- Aurora HTTPS only.",
            )
            return
        if transport is not Transport.HTTPS:
            return

        client = build_client()
        # The demo agent with a live cert comes from Ankit; without it we can
        # still prove the negative path but must not claim the positive one.
        demo_agent = os.environ.get("TM_DEMO_AGENT")

        with self.cell("S4.1", "Verify a known-good cert", transport, owner="Ankit") as c:
            if not demo_agent:
                raise NotImplementedError(
                    "TM_DEMO_AGENT is not set. Ask Ankit for the agent id or "
                    "ANS name that will be on stage, then re-run. Do not mark "
                    "this green off the back of S4.2."
                )
            verification = client.agentcert.verify(demo_agent)
            found = getattr(verification, "found", None)
            verified = getattr(verification, "verified", None)
            c.detail = f"agent={demo_agent} found={found} verified={verified}"
            c.status = Status.PASS if (found and verified) else Status.FAIL

        with self.cell("S4.2", "Unknown agent is a value, not an exception", transport) as c:
            verification = client.agentcert.verify(UNKNOWN_AGENT)
            found = getattr(verification, "found", None)
            c.detail = f"found={found} (no exception raised)"
            c.status = Status.PASS if found is False else Status.FAIL
            if found is not False:
                c.detail += " -- expected found=False for an unknown agent"

        with self.cell("S4.3", "Public verify URL is reachable unauthenticated", transport) as c:
            import urllib.request

            target = demo_agent or UNKNOWN_AGENT
            url = f"{base_url()}/v1/verify/{target}/"
            request = urllib.request.Request(url, headers={"User-Agent": "sku-e2e"})
            with urllib.request.urlopen(request, timeout=20) as response:
                code = response.status
            c.detail = f"GET {url} -> {code}"
            c.evidence.append(url)
            c.status = Status.PASS if code == 200 else Status.FAIL
