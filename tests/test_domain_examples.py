"""The domain examples are teaching material, but two of their behaviours are
security properties and must not rot."""

import re
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples"))

import pytest

from _llm import parse_json_reply
from insurance_agent import AUTO_PAY_CEILING_USD, redact
from lending_agent import ACTION_FOR, SYSTEM_PROMPT


# -- insurance: redaction happens before the prompt ------------------------

@pytest.mark.parametrize(
    "leak",
    ["DOB 1972-11-30", "MBR-222-333", "Alex Placeholder", "smoke inhalation"],
)
def test_redaction_removes_identifiers_and_health_info(leak):
    narrative = (
        "Policyholder Alex Placeholder (DOB 1972-11-30, member ID MBR-222-333) "
        "reports smoke inhalation, treated at hospital."
    )
    assert leak in narrative, "fixture no longer contains what it claims to"
    assert leak not in redact(narrative)


def test_redaction_leaves_the_claim_readable():
    """Over-redacting is its own failure -- the model still has to triage."""
    out = redact("Policyholder Jordan Fake reports a cracked windscreen. No injuries.")
    assert "windscreen" in out and "No injuries" in out


# -- lending: the prompt must not invite protected characteristics ---------

@pytest.mark.parametrize(
    "characteristic", ["race", "ethnicity", "sex", "religion", "national origin", "age", "marital status"]
)
def test_lending_prompt_forbids_protected_characteristics(characteristic):
    assert characteristic in SYSTEM_PROMPT.lower()
    assert "never consider" in SYSTEM_PROMPT.lower()


def test_decline_is_a_distinct_gated_action():
    """A decline must map to its own tool so a policy can gate it alone.
    Collapsing it into 'approve' would make the ECOA control unenforceable."""
    assert ACTION_FOR["decline"] != ACTION_FOR["auto_approve"]
    assert "decline" in ACTION_FOR["decline"]


# -- both: never act on an unparseable model reply -------------------------

@pytest.mark.parametrize("bad", ["", "I think we should approve it!", "```json\n{broken", "null"])
def test_unparseable_replies_never_yield_a_decision(bad):
    """The agents act only on a parsed `decision`/`disposition`. Anything the
    parser cannot read must therefore produce neither -- a guessed default
    here would be an agent acting on a reply nobody understood."""
    result = parse_json_reply(bad)
    if result is None:
        return
    assert isinstance(result, dict)
    assert "decision" not in result
    assert "disposition" not in result


def test_payout_ceiling_is_a_number_not_a_suggestion():
    assert isinstance(AUTO_PAY_CEILING_USD, int) and AUTO_PAY_CEILING_USD > 0
