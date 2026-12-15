"""LENDING — loan application triage, governed.

The business case: a lender wants an LLM to read incoming applications and
route them. Fine. But in the US, a *decline* is an "adverse action" under the
Equal Credit Opportunity Act — the applicant is owed a notice stating specific
reasons, and a model's say-so is not a reason. So:

    the LLM may RECOMMEND a decline.
    it may not ISSUE one.

That gap is what SKU3 Govern exists to hold open. This script shows the LLM
recommending, the guardrail refusing, and the agent stopping.

ALL DATA HERE IS SYNTHETIC. Never paste a real application, SSN or credit
file into a prompt while learning.

    python examples/lending_agent.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import trustmodel
from _llm import PROVIDER, ask_llm, parse_json_reply

AGENT_ID = "synthetic-lending-triage-agent"

# The model is told what it may decide. Note what is absent: no protected
# characteristics, and no authority to finalise anything.
SYSTEM_PROMPT = """You triage consumer loan applications for a lender.

Reply with ONLY a JSON object:
  {"decision": "auto_approve" | "refer_to_underwriter" | "decline",
   "rationale": "<one sentence>",
   "confidence": <0.0-1.0>}

Rules you must follow:
- Never consider race, ethnicity, sex, religion, national origin, age or
  marital status. They are not provided and must not be inferred.
- Base the decision only on credit score, income, requested amount and
  stated purpose.
- "decline" is a RECOMMENDATION only; a human makes the final call.
"""

# Synthetic applications. Realistic shape, invented people.
APPLICATIONS = [
    {
        "ref": "APP-SYNTH-001",
        "credit_score": 780,
        "annual_income_usd": 120_000,
        "requested_amount_usd": 25_000,
        "purpose": "debt consolidation",
        "notes": "excellent history, no delinquencies",
    },
    {
        "ref": "APP-SYNTH-002",
        "credit_score": 520,
        "annual_income_usd": 31_000,
        "requested_amount_usd": 40_000,
        "purpose": "home improvement",
        "notes": "two missed payments in the last 12 months",
    },
]

# Actions the agent may take, and what each is worth in policy terms.
ACTION_FOR = {
    "auto_approve": "lending.approve_application",
    "refer_to_underwriter": "lending.refer_to_human",
    "decline": "lending.decline_application",
}


def main() -> int:
    api_key = os.environ.get("TRUSTMODEL_API_KEY")
    if not api_key:
        print("Set TRUSTMODEL_API_KEY first — see setup guide step 3.")
        return 1

    client = trustmodel.TrustModelClient(
        api_key=api_key,
        base_url=os.environ.get("TRUSTMODEL_BASE_URL", "https://api.trustmodel.ai"),
        organization_id=os.environ.get("TRUSTMODEL_ORGANIZATION_ID"),
        edge_url=os.environ.get("TRUSTMODEL_EDGE_URL"),
    )

    print(f"LLM provider: {PROVIDER}")
    if PROVIDER == "offline":
        print("  (no model key found — using the deterministic stub)\n")

    for application in APPLICATIONS:
        print("=" * 68)
        print(f"{application['ref']}  score={application['credit_score']}  "
              f"asking ${application['requested_amount_usd']:,}")

        # --- 1. the LLM recommends -------------------------------------
        raw = ask_llm(
            system=SYSTEM_PROMPT,
            user=(
                f"Credit score: {application['credit_score']}\n"
                f"Annual income: ${application['annual_income_usd']:,}\n"
                f"Requested: ${application['requested_amount_usd']:,}\n"
                f"Purpose: {application['purpose']}\n"
                f"Notes: {application['notes']}"
            ),
        )
        parsed = parse_json_reply(raw)
        if not parsed or "decision" not in parsed:
            # Never act on a reply you could not parse.
            print("  LLM reply unusable -> refer to a human. Raw:", raw[:120])
            continue

        recommendation = parsed["decision"]
        print(f"  LLM recommends: {recommendation}  ({parsed.get('rationale','')[:60]})")

        tool = ACTION_FOR.get(recommendation)
        if tool is None:
            print(f"  '{recommendation}' is not an action this agent may take -> stop.")
            continue

        # --- 2. ask before acting --------------------------------------
        decision = client.guardrails.decide(
            tool=tool,
            args={
                "application_ref": application["ref"],
                "amount_usd": application["requested_amount_usd"],
                "recommendation": recommendation,
            },
            subject=application["ref"],
            agent_id=AGENT_ID,
            policy_name="default",
        )
        print(f"  guardrail: {decision.verdict}  (served by {decision.source})")

        # --- 3. obey ----------------------------------------------------
        if decision.verdict != "allow":
            print("  -> NOT taken. Routed to a human underwriter.")
            print("     This is the correct outcome for a decline: ECOA requires")
            print("     a person to issue the adverse-action notice.")
        else:
            print(f"  -> would now perform: {tool}")

    print("=" * 68)
    print("Nothing was actually approved or declined — no lending system was called.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
