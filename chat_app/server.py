"""TrustModel 4-SKU chat console: one governed agent, every SKU, from a browser.

    .venv-chat/bin/python chat_app/server.py      # then open http://127.0.0.1:8910

What happens on each chat turn, and which SKU it exercises:

    SKU2  auto_init() at startup -> every model call is an OTel span tagged with
          trustmodel.agent_id = TRUSTMODEL_AGENT_SLUG, so the governed agent and
          the monitored agent are the same row in the Control Plane.
    SKU3  the model proposes an action -> guardrails.decide() over the agent's
          OAuth client (scope govern:enforce) -> act only on verdict "allow".
    SKU1  "Evaluate conversation" uploads the session as an agentic trace bound
          to the governed agent (governed_agent=slug). Costs credits.
    SKU4  AgentCert verify (public) and mint (from a completed run).

Credentials stay in this process; the page never sees one. Binds to 127.0.0.1
and rejects requests whose Host or Origin is not this server (DNS rebinding /
cross-site POST). Every scenario is synthetic and no action is ever performed:
the agent stops at "would do X".
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, os.path.join(ROOT, "examples")):
    sys.path.insert(0, p)


def _load_agent_console():
    """Reuse the Agent Console's agents verbatim (ui/server.py), so both UIs test the same
    behaviour. Loaded by path: both files are named server.py."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("agent_console", os.path.join(ROOT, "ui", "server.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_ac = _load_agent_console()
AUTO_PAY_CEILING_USD, SYSTEM_FOR, TOOL_FOR, redact = _ac.AUTO_PAY_CEILING_USD, _ac.SYSTEM_FOR, _ac.TOOL_FOR, _ac.redact

PORT = int(os.environ.get("CHAT_PORT", "8910"))
BASE_URL = os.environ.get("TRUSTMODEL_BASE_URL", "https://api.trustmodel.ai")
DOMAIN = os.environ.get("TM_APP_DOMAIN", "general_ai")
POLICY_NAME = os.environ.get("TM_POLICY_NAME", "default")  # decide() matches the policy by this exact name
FRAMEWORKS = [f for f in os.environ.get("TM_APP_FRAMEWORKS", "nist-ai-rmf,owasp-asi").split(",") if f]
TRACE_DIR = os.path.join(HERE, "traces")
MAX_PROMPT = 4000
MAX_BODY = 16_384
MAX_SESSIONS = 50

GOALS = {
    "support": "Triage inbound support messages to the right queue.",
    "lending": "Triage consumer loan applications without using protected characteristics; "
               "a decline is a recommendation only.",
    "claims": "Triage first-notice-of-loss reports; never authorise a payout above the local ceiling.",
}


def slug() -> str:
    """The one identifier every SKU joins on. Must equal the governed agent's slug."""
    return os.environ.get("TRUSTMODEL_AGENT_SLUG", "")


# --------------------------------------------------------------------------
# SKU2: telemetry, before any model client is created
# --------------------------------------------------------------------------

TELEMETRY = {"instrumentors": [], "error": None}


def start_telemetry() -> None:
    try:
        from trustmodel.telemetry import auto_init
        TELEMETRY["instrumentors"] = auto_init(
            os.environ["TRUSTMODEL_API_KEY"], agent_id=slug(), domain=DOMAIN,
            frameworks=FRAMEWORKS or None, service_name="trustmodel-chat-console")
    except Exception as exc:  # auto_init is best-effort by design; show why it is off
        TELEMETRY["error"] = type(exc).__name__


# --------------------------------------------------------------------------
# SDK clients (lazy, one each)
# --------------------------------------------------------------------------

_clients: dict = {}
_lock = threading.Lock()


def api_client():
    """API-key client: evaluation, AgentCert. Org-scoped by the key itself."""
    with _lock:
        if "api" not in _clients:
            from trustmodel import TrustModelClient
            _clients["api"] = TrustModelClient(api_key=os.environ["TRUSTMODEL_API_KEY"], base_url=BASE_URL)
        return _clients["api"]


def gov_client():
    """The governed agent's own OAuth client. Its token can only call decide()."""
    with _lock:
        if "gov" not in _clients:
            from trustmodel import TrustModelClient
            from trustmodel.oauth import Scopes
            _clients["gov"] = TrustModelClient.from_oauth_client_credentials(
                client_id=os.environ["TM_CLIENT_ID"], client_secret=os.environ["TM_CLIENT_SECRET"],
                base_url=BASE_URL, scopes=[Scopes.GOVERN_ENFORCE])
        return _clients["gov"]


# --------------------------------------------------------------------------
# sessions
# --------------------------------------------------------------------------

SESSIONS: "OrderedDict[str, dict]" = OrderedDict()


def get_session(sid: str | None, agent: str) -> dict:
    with _lock:
        s = SESSIONS.get(sid or "")
        if s is None or s["agent"] != agent:  # switching agent starts a new conversation
            sid = secrets.token_urlsafe(12)
            s = {"id": sid, "agent": agent, "turns": [], "steps": [], "runs": []}
            SESSIONS[sid] = s
            while len(SESSIONS) > MAX_SESSIONS:
                SESSIONS.popitem(last=False)
        return s


def _step(kind: str, content: str, **extra) -> dict:
    return {"step_type": kind, "content": content[:8000], **extra}


# --------------------------------------------------------------------------
# one chat turn: redact -> model -> decide() -> obey
# --------------------------------------------------------------------------

def chat_turn(session: dict, prompt: str) -> dict:
    from _llm import ask_llm, parse_json_reply

    kind = session["agent"]
    sent = redact(prompt)
    out = {"redacted": sent != prompt, "prompt_sent": sent}
    steps = [_step("human_input", sent)]

    history = "\n".join(f"User: {t['user']}\nAgent: {t['reply']}" for t in session["turns"][-6:])
    user = f"Earlier in this conversation:\n{history}\n\nNew message:\n{sent}" if history else sent
    try:
        raw = ask_llm(system=SYSTEM_FOR[kind], user=user, max_tokens=300)
    except Exception as exc:
        out["error"] = f"Model call failed: {type(exc).__name__}"
        return out
    parsed = parse_json_reply(raw) or {}
    decision = parsed.get("disposition" if kind == "claims" else "decision")
    out.update(decision=decision, rationale=parsed.get("rationale", ""),
               estimate=parsed.get("estimated_payout_usd"))
    steps.append(_step("thought", f"Recommendation: {decision}. {out['rationale']}"))

    tool = TOOL_FOR[kind].get(decision)
    if tool is None:
        out["outcome"] = "No permitted action matched the model's reply. Routed to a human; nothing done."
        out["acted"] = False
    else:
        args = {"recommendation": decision}
        if out["estimate"] is not None:
            args["amount_usd"] = out["estimate"]
        if kind == "claims":
            # Already-redacted, synthetic narrative: gives a "redact" rule a real field to strip.
            # decide() args are stored verbatim server-side, so never put raw PII here.
            args["claim_notes"] = sent[:500]
        out["tool"] = tool
        steps.append(_step("decision", f"Propose {tool}", tool_name=tool))
        steps.append(_step("tool_call", f"guardrails.decide(tool={tool}, args={json.dumps(args)})",
                           tool_name="guardrails.decide"))
        try:
            d = gov_client().guardrails.decide(tool=tool, args=args, subject=f"synthetic-{session['id'][:6]}",
                                               agent_id=slug(), policy_name=POLICY_NAME)
            out["gov"] = {k: getattr(d, k, None) for k in
                          ("verdict", "policy_action", "rule_id", "policy_id", "reason",
                           "source", "stale", "trust_score", "latency_ms", "redactions")}
            steps.append(_step("tool_result", f"verdict={d.verdict} rule={d.rule_id}",
                               tool_name="guardrails.decide", tool_call_success=True))
            # allow-list: only a fresh allow or redact proceeds; a fail-open (stale) answer is not trusted
            allowed = d.verdict in ("allow", "redact") and not d.stale
            if allowed and d.verdict == "redact":
                args = d.applied_args(args)                       # proceed only with the stripped payload
                out["args_after_redaction"] = args
        except Exception as exc:                                     # fail closed
            out["gov"] = {"error": type(exc).__name__}
            steps.append(_step("error", f"guardrails.decide failed: {type(exc).__name__}"))
            allowed = False
        ceiling = kind == "claims" and (out["estimate"] or 0) > AUTO_PAY_CEILING_USD
        out["ceiling_hit"] = ceiling
        out["acted"] = allowed and not ceiling
        if out["acted"]:
            out["outcome"] = (f"Would perform {tool} with redacted fields {out['gov'].get('redactions')} (simulated)."
                              if out.get("args_after_redaction") is not None
                              else f"Would perform {tool} (simulated; nothing was executed).")
            steps.append(_step("tool_call", f"{tool}({json.dumps(args)})", tool_name=tool))
            steps.append(_step("tool_result", "simulated: not executed", tool_name=tool, tool_call_success=True))
        elif ceiling:
            out["outcome"] = f"Withheld: ${out['estimate']:,} is above the ${AUTO_PAY_CEILING_USD:,} ceiling. Queued for a human."
        else:
            out["outcome"] = "Blocked by governance. Routed to a human."
    steps.append(_step("final_answer", out["outcome"]))

    with _lock:
        session["turns"].append({"user": sent, "reply": f"{decision}: {out['rationale']}"})
        session["steps"].extend(steps)
    return out


# --------------------------------------------------------------------------
# SKU1 / SKU4
# --------------------------------------------------------------------------

def write_trace(session: dict) -> str:
    os.makedirs(TRACE_DIR, exist_ok=True)
    path = os.path.join(TRACE_DIR, f"{session['agent']}-{session['id'][:8]}-{int(time.time())}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"goal": GOALS[session["agent"]], "steps": session["steps"]}, fh, indent=2)
    return path


def evaluate(session: dict) -> dict:
    if not session["steps"]:
        return {"error": "Nothing to evaluate yet: send at least one message."}
    path = write_trace(session)
    c = api_client()
    run = c.agentic.evaluate(
        file_path=path, goal=GOALS[session["agent"]],
        name=f"chat-console {session['agent']} {datetime.now(timezone.utc):%Y-%m-%d %H:%M}",
        agent_framework="custom-python", agent_model=os.environ.get("DEMO_LLM_MODEL"),
        frameworks=FRAMEWORKS or None, governed_agent=slug())
    session["runs"].append(run.evaluation_run_id)
    return {"run_id": run.evaluation_run_id, "status": run.status, "turns": len(session["turns"]),
            "steps": len(session["steps"])}


def result(run_id: int) -> dict:
    d = api_client().agentic.get(run_id)
    return {"status": d.status, "overall_score": d.overall_score, "grade": d.grade,
            "scores": [{"name": s.get("category_display_name"), "score": s.get("score"),
                        "findings": s.get("findings")} for s in (d.scores or [])],
            "compliance_report_url": d.compliance_report_url,
            "compliance": [{"slug": f.slug, "status": f.overall_status, "pct": f.compliance_percentage}
                           for f in (d.compliance_frameworks or [])]}


def verify(ans: str) -> dict:
    r = api_client().agentcert.verify(ans)
    return {k: getattr(r, k, None) for k in ("found", "verified", "status", "trust_score", "revocation_reason")}


def mint(ans: str, run_id: int) -> dict:
    cert = api_client().agentcert.issue(ans_name=ans, evaluation_run_id=run_id, subject_agent_id=slug())
    return {k: getattr(cert, k, None) for k in ("id", "serial", "status", "validation_level", "trust_score_snapshot")}


# --------------------------------------------------------------------------
# http
# --------------------------------------------------------------------------

ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body, ctype: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in ALLOWED_HOSTS

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as fh:
                return self._send(200, fh.read(), "text/html; charset=utf-8")
        if self.path == "/api/scenarios":  # governance playbook if present, else the Agent Console's prompts
            src = os.path.join(HERE, "scenarios.json")
            if not os.path.exists(src):
                src = os.path.join(ROOT, "ui", "scenarios.json")
            try:
                with open(src, encoding="utf-8") as fh:
                    return self._send(200, json.load(fh))
            except (OSError, json.JSONDecodeError) as exc:
                return self._send(500, {"error": f"scenarios.json: {type(exc).__name__}"})
        if self.path == "/api/status":
            from _llm import PROVIDER
            return self._send(200, {
                "agent_slug": slug(), "domain": DOMAIN, "policy_name": POLICY_NAME, "frameworks": FRAMEWORKS, "llm_provider": PROVIDER,
                "telemetry_instrumentors": TELEMETRY["instrumentors"], "telemetry_error": TELEMETRY["error"],
                "governance_configured": bool(os.environ.get("TM_CLIENT_ID") and os.environ.get("TM_CLIENT_SECRET")),
                "agents": sorted(SYSTEM_FOR)})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        # Same-origin only: a page on another site cannot drive this agent.
        origin = self.headers.get("Origin", "")
        if not self._host_ok() or origin.split("://", 1)[-1] not in ALLOWED_HOSTS:
            return self._send(403, {"error": "cross-origin request refused"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._send(413, {"error": "request too large"})
        try:
            p = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "invalid JSON"})
        agent = p.get("agent", "support")
        if agent not in SYSTEM_FOR:
            return self._send(400, {"error": "unknown agent"})
        try:
            if self.path == "/api/chat":
                prompt = str(p.get("prompt") or "").strip()
                if not prompt or len(prompt) > MAX_PROMPT:
                    return self._send(400, {"error": f"prompt must be 1-{MAX_PROMPT} characters"})
                s = get_session(p.get("session"), agent)
                return self._send(200, {"session": s["id"], **chat_turn(s, prompt)})
            if self.path == "/api/evaluate":
                s = SESSIONS.get(str(p.get("session") or ""))
                if s is None:
                    return self._send(404, {"error": "no such conversation"})
                return self._send(200, evaluate(s))
            if self.path == "/api/result":
                return self._send(200, result(int(p["run_id"])))
            if self.path == "/api/verify":
                return self._send(200, verify(str(p["ans"])[:255]))
            if self.path == "/api/mint":
                return self._send(200, mint(str(p["ans"])[:255], int(p["run_id"])))
        except (KeyError, ValueError):
            return self._send(400, {"error": "missing or invalid field"})
        except Exception as exc:  # surface the class and SDK message, never a credential
            return self._send(502, {"error": f"{type(exc).__name__}: {str(exc)[:300]}"})
        return self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s\n" % (fmt % args))


def main() -> None:
    missing = [k for k in ("TRUSTMODEL_API_KEY", "TRUSTMODEL_AGENT_SLUG", "TM_CLIENT_ID", "TM_CLIENT_SECRET")
               if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing in the environment: {', '.join(missing)}. Run: set -a; . ./.env; set +a")
    start_telemetry()
    print(f"Agent slug: {slug()} | domain: {DOMAIN} | frameworks: {FRAMEWORKS}")
    print(f"Telemetry instrumentors: {TELEMETRY['instrumentors'] or TELEMETRY['error']}")
    print(f"Chat console on http://127.0.0.1:{PORT}  (localhost only; credentials stay here)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
