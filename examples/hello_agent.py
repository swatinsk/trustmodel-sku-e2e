"""Your first TrustModel agent — Python.

Run it:
    export TRUSTMODEL_API_KEY='tm-...'
    export TRUSTMODEL_ORGANIZATION_ID='your-org-id'
    python examples/hello_agent.py

It does four things, one per SKU, and prints what happened at each step.
Nothing here touches production data: the agent is offline and every
identifier is synthetic.
"""

import os
import sys

import trustmodel


# ---------------------------------------------------------------------------
# 1. The agent itself. Deliberately dumb -- an agent is just "code that decides
#    something". Yours will call an LLM; this one uses keywords so the guide
#    works with no model access.
# ---------------------------------------------------------------------------
class SupportAgent:
    AGENT_ID = "synthetic-support-agent"

    def decide(self, message: str) -> dict:
        low = message.lower()
        if "refund" in low:
            return {"action": "email.send", "args": {"to": "billing@example.invalid"}}
        if "outage" in low:
            return {"action": "escalate", "args": {"severity": "high"}}
        return {"action": "reply", "args": {"text": "Thanks, looking into it."}}


def main() -> int:
    api_key = os.environ.get("TRUSTMODEL_API_KEY")
    if not api_key:
        print("Set TRUSTMODEL_API_KEY first. See the setup guide, step 3.")
        return 1

    # organization_id becomes the X-Organization-ID header. Several endpoints
    # return 400 organization_required without it.
    client = trustmodel.TrustModelClient(
        api_key=api_key,
        base_url=os.environ.get("TRUSTMODEL_BASE_URL", "https://api.trustmodel.ai"),
        organization_id=os.environ.get("TRUSTMODEL_ORGANIZATION_ID"),
        edge_url=os.environ.get("TRUSTMODEL_EDGE_URL"),  # optional
    )
    agent = SupportAgent()

    print("== 0. Is the key working? ==")
    print("   credits:", client.credits.get_balance())

    print("\n== 1. The agent decides something (no network) ==")
    plan = agent.decide("I need a refund for last month")
    print("   agent wants to:", plan["action"], plan["args"])

    print("\n== 2. SKU3 Govern — ask permission BEFORE acting ==")
    decision = client.guardrails.decide(
        tool=plan["action"],
        args=plan["args"],
        subject="synthetic-user-1",
        agent_id=agent.AGENT_ID,
        policy_name="default",     # pass it explicitly; omitting it warns
    )
    print("   verdict:", decision.verdict, "| served by:", decision.source)
    if decision.verdict != "allow":
        print("   -> blocked, so the agent does NOT act. This is the point.")

    print("\n== 3. SKU4 AgentCert — does this agent have a certificate? ==")
    verification = client.agentcert.verify(agent.AGENT_ID)
    print("   found:", verification.found, "| verified:", verification.verified)
    print("   (found=False is normal for a synthetic agent -- it is a value,")
    print("    not an error. The SDK maps 404 to found=False on purpose.)")

    print("\n== 4. SKU1 Eval — score a model ==")
    print("   Skipped by default: it spends credits and takes minutes.")
    print("   Set TM_RUN_EVAL=1 to actually run it.")
    if os.environ.get("TM_RUN_EVAL") == "1":
        ev = client.evaluations.create(
            model_identifier=os.environ.get("TM_EVAL_MODEL", "gpt-4"),
            vendor_identifier=os.environ.get("TM_EVAL_VENDOR", "openai"),
            model_config_name="hello-agent-demo",
        )
        print("   created evaluation:", ev.id, ev.status)
        print("   poll it with: client.evaluations.get_status(%s)" % ev.id)

    print("\nDone. Every step above is one SKU.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
