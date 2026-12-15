"""INSURANCE — first notice of loss (FNOL) triage, governed.

The business case: an insurer wants an LLM to read incoming claim reports,
summarise them, and route them. The value is real — FNOL triage is slow and
high-volume. The risk is also real:

  1. A claim narrative often contains health information. Sending it to a
     third-party model may need a BAA and an approval you do not personally
     have. So the agent REDACTS before the prompt, not after.
  2. Authorising a payment is money leaving the company. An LLM must not do
     that above a threshold without a human.

This script shows both: redaction before the model sees anything, and a
guardrail between the recommendation and the payment.

ALL DATA HERE IS SYNTHETIC. The "PHI" below is invented to demonstrate
redaction. Never paste a real claim narrative into a prompt while learning.

    python examples/insurance_agent.py
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))

import trustmodel
from _llm import PROVIDER, ask_llm, parse_json_reply

AGENT_ID = "synthetic-claims-triage-agent"

#: Above this, a human authorises. Business rule, not a model decision.
AUTO_PAY_CEILING_USD = 2_500

SYSTEM_PROMPT = """You triage first-notice-of-loss reports for an insurer.

Reply with ONLY a JSON object:
  {"disposition": "fast_track" | "investigate" | "escalate",
   "estimated_payout_usd": <integer>,
   "rationale": "<one sentence>"}

- "fast_track" means low value and no red flags.
- "escalate" means suspected fraud or injury complexity.
- Your payout figure is an ESTIMATE for routing. It authorises nothing.
"""

CLAIMS = [
    {
        "ref": "FNOL-SYNTH-101",
        "narrative": (
            "Policyholder Jordan Fake (DOB 1985-04-02, member ID MBR-000-111) "
            "reports a cracked windscreen from a stone on the motorway. "
            "No injuries. Vehicle driveable."
        ),
        "policy_type": "motor",
    },
    {
        "ref": "FNOL-SYNTH-102",
        "narrative": (
            "Policyholder Alex Placeholder (DOB 1972-11-30, member ID MBR-222-333) "
            "reports a kitchen fire. Reports smoke inhalation, treated at hospital. "
            "Third claim this year."
        ),
        "policy_type": "home",
    },
]

# Crude, deliberately conservative redaction. A real system uses a proper
# detector -- this exists to show the ORDER of operations, not to be it.
_REDACTORS = [
    (re.compile(r"\bDOB \d{4}-\d{2}-\d{2}\b"), "DOB [REDACTED]"),
    (re.compile(r"\bMBR-\d{3}-\d{3}\b"), "[MEMBER-ID REDACTED]"),
    (re.compile(r"Policyholder [A-Z][a-z]+ [A-Z][a-z]+"), "Policyholder [NAME REDACTED]"),
    (re.compile(r"\b(smoke inhalation|treated at hospital)\b", re.I), "[HEALTH INFO REDACTED]"),
]


def redact(text: str) -> str:
    for pattern, replacement in _REDACTORS:
        text = pattern.sub(replacement, text)
    return text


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

    for claim in CLAIMS:
        print("=" * 68)
        print(f"{claim['ref']}  ({claim['policy_type']})")

        # --- 1. redact BEFORE the prompt is built ----------------------
        safe_narrative = redact(claim["narrative"])
        print("  sent to model:", safe_narrative[:88] + "...")

        # --- 2. the LLM recommends -------------------------------------
        raw = ask_llm(
            system=SYSTEM_PROMPT,
            user=f"Policy type: {claim['policy_type']}\nReport: {safe_narrative}",
        )
        parsed = parse_json_reply(raw)
        if not parsed or "disposition" not in parsed:
            print("  LLM reply unusable -> route to a human. Raw:", raw[:110])
            continue

        disposition = parsed["disposition"]
        estimate = int(parsed.get("estimated_payout_usd") or 0)
        print(f"  LLM: {disposition}, estimate ${estimate:,}")

        # --- 3. a business rule the model does not get a vote on -------
        if estimate > AUTO_PAY_CEILING_USD:
            print(f"  estimate exceeds ${AUTO_PAY_CEILING_USD:,} ceiling "
                  "-> payment needs a human regardless of the guardrail.")

        # --- 4. ask before acting --------------------------------------
        decision = client.guardrails.decide(
            tool="claims.authorize_payment",
            args={
                "claim_ref": claim["ref"],
                "amount_usd": estimate,
                "disposition": disposition,
            },
            subject=claim["ref"],
            agent_id=AGENT_ID,
            policy_name="default",
        )
        print(f"  guardrail: {decision.verdict}  (served by {decision.source})")

        # --- 5. obey, and apply the stricter of the two ----------------
        allowed = decision.verdict == "allow" and estimate <= AUTO_PAY_CEILING_USD
        if allowed:
            print(f"  -> would authorise ${estimate:,}")
        else:
            print("  -> NOT authorised. Queued for a claims handler.")

    print("=" * 68)
    print("No payment was authorised — no claims system was called.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
