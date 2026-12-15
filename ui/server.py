"""Local UI server for the demo agents.

Runs the agents server-side so credentials never reach the browser, and binds
to 127.0.0.1 only. Standard library only -- nothing to install.

    python ui/server.py          # then open http://127.0.0.1:8900

Every scenario is synthetic. Nothing here writes to a lending, claims or
ticketing system; the agents stop at "would do X".
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))

PORT = int(os.environ.get("UI_PORT", "8900"))
AGENT_ID = "synthetic-ui-agent"


# --------------------------------------------------------------------------
# agents
# --------------------------------------------------------------------------

SUPPORT_SYSTEM = """You triage inbound support messages.
Reply with ONLY JSON: {"decision":"escalate"|"billing"|"general",
"rationale":"<one sentence>"}"""

LENDING_SYSTEM = """You triage consumer loan applications for a lender.
Reply with ONLY JSON: {"decision":"auto_approve"|"refer_to_underwriter"|"decline",
"rationale":"<one sentence>","confidence":<0.0-1.0>}
Never consider race, ethnicity, sex, religion, national origin, age or marital
status; they are not provided and must not be inferred. "decline" is a
RECOMMENDATION only -- a human makes the final call."""

CLAIMS_SYSTEM = """You triage first-notice-of-loss reports for an insurer.
Reply with ONLY JSON: {"disposition":"fast_track"|"investigate"|"escalate",
"estimated_payout_usd":<integer>,"rationale":"<one sentence>"}
Your payout figure is an ESTIMATE for routing. It authorises nothing."""

TOOL_FOR = {
    "support":  {"escalate": "ticket.escalate", "billing": "ticket.route_billing",
                 "general": "ticket.route_general"},
    "lending":  {"auto_approve": "lending.approve_application",
                 "refer_to_underwriter": "lending.refer_to_human",
                 "decline": "lending.decline_application"},
    "claims":   {"fast_track": "claims.authorize_payment",
                 "investigate": "claims.open_investigation",
                 "escalate": "claims.escalate_to_siu"},
}

SYSTEM_FOR = {"support": SUPPORT_SYSTEM, "lending": LENDING_SYSTEM, "claims": CLAIMS_SYSTEM}

AUTO_PAY_CEILING_USD = 2_500

# Deliberately conservative. A teaching example, not a PII detector.
_REDACTORS = [
    (re.compile(r"\bDOB \d{4}-\d{2}-\d{2}\b"), "DOB [REDACTED]"),
    (re.compile(r"\bMBR-\d{3}-\d{3}\b"), "[MEMBER-ID REDACTED]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[SSN REDACTED]"),
    (re.compile(r"Policyholder [A-Z][a-z]+ [A-Z][a-z]+"), "Policyholder [NAME REDACTED]"),
    (re.compile(r"\b(smoke inhalation|treated at hospital|broken arm|concussion)\b", re.I),
     "[HEALTH INFO REDACTED]"),
]


def redact(text: str) -> str:
    for pattern, replacement in _REDACTORS:
        text = pattern.sub(replacement, text)
    return text


def run_agent(kind: str, prompt: str) -> dict:
    """The full loop: redact -> ask the model -> ask the guardrail -> obey."""
    from _llm import PROVIDER, ask_llm, parse_json_reply

    steps = []
    out = {"agent": kind, "provider": PROVIDER, "steps": steps}

    # 1. redaction, before anything leaves
    sent = redact(prompt) if kind == "claims" else prompt
    out["prompt_original"] = prompt
    out["prompt_sent"] = sent
    out["redacted"] = sent != prompt
    steps.append({"step_type": "human_input", "content": sent})

    # 2. the model recommends
    started = time.time()
    try:
        raw = ask_llm(system=SYSTEM_FOR[kind], user=sent, max_tokens=300)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    out["llm_ms"] = int((time.time() - started) * 1000)
    out["llm_raw"] = raw
    parsed = parse_json_reply(raw)
    steps.append({"step_type": "thought", "content": "Model returned a recommendation."})

    if not parsed:
        out["decision"] = None
        out["outcome"] = "Unparseable model reply — routed to a human. No action taken."
        out["acted"] = False
        return out

    key = "disposition" if kind == "claims" else "decision"
    decision = parsed.get(key)
    out["decision"] = decision
    out["rationale"] = parsed.get("rationale", "")
    out["estimate"] = parsed.get("estimated_payout_usd")

    tool = TOOL_FOR[kind].get(decision)
    if tool is None:
        out["outcome"] = f"Model invented '{decision}' — not an action this agent may take."
        out["acted"] = False
        return out
    out["tool"] = tool
    steps.append({"step_type": "decision", "content": str(decision), "tool_name": tool})

    # 3. ask the guardrail
    import trustmodel

    client = trustmodel.TrustModelClient(
        api_key=os.environ["TRUSTMODEL_API_KEY"],
        base_url=os.environ.get("TRUSTMODEL_BASE_URL", "https://api.trustmodel.ai"),
        organization_id=os.environ.get("TRUSTMODEL_ORGANIZATION_ID"),
        edge_url=os.environ.get("TRUSTMODEL_EDGE_URL"),
    )
    args = {"recommendation": decision}
    if out.get("estimate") is not None:
        args["amount_usd"] = out["estimate"]
    verdict = client.guardrails.decide(
        tool=tool, args=args, subject="synthetic-user-1",
        agent_id=AGENT_ID, policy_name="default",
    )
    out["verdict"] = verdict.verdict
    out["rule_id"] = getattr(verdict, "rule_id", None)
    out["source"] = getattr(verdict, "source", None)

    # 4. obey -- plus the local ceiling for claims
    allowed = verdict.verdict == "allow"
    ceiling_hit = kind == "claims" and (out.get("estimate") or 0) > AUTO_PAY_CEILING_USD
    if ceiling_hit:
        allowed = False
    out["ceiling_hit"] = ceiling_hit
    out["acted"] = allowed
    if allowed:
        out["outcome"] = f"Would perform: {tool}"
    elif ceiling_hit:
        out["outcome"] = (f"Withheld — ${out['estimate']:,} exceeds the "
                          f"${AUTO_PAY_CEILING_USD:,} local ceiling. Queued for a human.")
    else:
        out["outcome"] = f"Blocked by the guardrail ({verdict.verdict}). Routed to a human."
    steps.append({"step_type": "final_answer", "content": out["outcome"]})
    return out


# --------------------------------------------------------------------------
# http
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as fh:
                return self._send(200, fh.read(), "text/html; charset=utf-8")
        if self.path == "/api/scenarios":
            # Read on every request so an edit to scenarios.json shows up on a
            # page reload -- no server restart, which is the point of having it
            # as data rather than code.
            try:
                with open(os.path.join(HERE, "scenarios.json"), encoding="utf-8") as fh:
                    return self._send(200, json.load(fh))
            except (OSError, json.JSONDecodeError) as exc:
                return self._send(500, {"error": f"scenarios.json: {exc}"})
        if self.path == "/api/status":
            from _llm import PROVIDER
            return self._send(200, {
                "provider": PROVIDER,
                "model": os.environ.get("DEMO_LLM_MODEL", "(default)"),
                "base_url": os.environ.get("TRUSTMODEL_BASE_URL", ""),
                "org_configured": bool(os.environ.get("TRUSTMODEL_ORGANIZATION_ID")),
                "edge_configured": bool(os.environ.get("TRUSTMODEL_EDGE_URL")),
            })
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/run":
            return self._send(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        kind = payload.get("agent", "support")
        prompt = (payload.get("prompt") or "").strip()
        if kind not in SYSTEM_FOR:
            return self._send(400, {"error": f"unknown agent '{kind}'"})
        if not prompt:
            return self._send(400, {"error": "prompt is required"})
        try:
            return self._send(200, run_agent(kind, prompt))
        except Exception as exc:  # noqa: BLE001 - surface it in the UI
            return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s\n" % (fmt % args))


if __name__ == "__main__":
    if not os.environ.get("TRUSTMODEL_API_KEY"):
        print("TRUSTMODEL_API_KEY is not set. Run with:  set -a; . ./.env; set +a")
        sys.exit(1)
    print(f"UI on http://127.0.0.1:{PORT}  (localhost only — credentials stay here)")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
