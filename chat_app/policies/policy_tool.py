"""Load the demo governance policy into your TrustModel org, and read back decisions.

    # 1. show what would be sent (no network)
    .venv-chat/bin/python chat_app/policies/policy_tool.py upload
    # 2. send it (writes ONE named policy in your org; does not touch "default")
    .venv-chat/bin/python chat_app/policies/policy_tool.py upload --yes
    # 3. recent decisions for your agent, from the same store the Live Stream reads
    .venv-chat/bin/python chat_app/policies/policy_tool.py decisions

Why an API call and not Policy Studio: decide() reads the policy store that
POST /api/v1/guardrails/policies writes (AgtLoadedPolicy). A Studio publish
writes a different store, which is only consulted for orgs enrolled on the
shared evaluator (aurora-gateway agt_adapter/adapter.py, edge_control/views.py).

Needs TRUSTMODEL_API_KEY and TRUSTMODEL_ORGANIZATION_ID in the environment.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("TRUSTMODEL_BASE_URL", "https://api.trustmodel.ai").rstrip("/")
NAME = os.environ.get("TM_POLICY_NAME", "chat-console-demo")


def _headers() -> dict:
    missing = [k for k in ("TRUSTMODEL_API_KEY", "TRUSTMODEL_ORGANIZATION_ID") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing: {', '.join(missing)}. Run: set -a; . ./.env; set +a")
    return {"X-API-Key": os.environ["TRUSTMODEL_API_KEY"],
            "X-Organization-ID": os.environ["TRUSTMODEL_ORGANIZATION_ID"],
            "Content-Type": "application/json", "Accept": "application/json"}


def _call(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(BASE + path, method=method, headers=_headers(),
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, (e.read() or b"")[:500].decode(errors="replace")


def upload(send: bool) -> None:
    yaml_text = open(os.path.join(HERE, "chat-console-demo.agt.yaml"), encoding="utf-8").read()
    body = {"policy_name": NAME, "policy_yaml": yaml_text}
    print(f"POST {BASE}/api/v1/guardrails/policies  policy_name={NAME}\n---\n{yaml_text}---")
    if not send:
        print("Dry run. Re-run with --yes to send. This writes only the policy named above.")
        return
    code, resp = _call("POST", "/api/v1/guardrails/policies", body)
    print(code, resp)
    if code in (200, 201):
        print(f"\nNow restart the chat app with TM_POLICY_NAME={NAME}")


def decisions() -> None:
    agent = os.environ.get("TRUSTMODEL_AGENT_SLUG", "")
    q = urllib.parse.urlencode({"agent_id": agent, "limit": 20})
    code, resp = _call("GET", f"/api/v1/guardrails/decisions?{q}")
    if code != 200:
        sys.exit(f"{code} {resp}")
    rows = resp.get("results", resp) if isinstance(resp, dict) else resp
    for d in rows if isinstance(rows, list) else []:
        print(f"{str(d.get('occurred_at', ''))[:19]}  {d.get('decision', ''):6}  {d.get('action_type', ''):30}  "
              f"{d.get('policy_name') or ''}  {d.get('rule_id') or ''}  {str(d.get('reason', ''))[:60]}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "upload":
        upload("--yes" in sys.argv)
    elif cmd == "decisions":
        decisions()
    else:
        sys.exit(__doc__)
