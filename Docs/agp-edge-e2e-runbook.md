# AGP Edge: test the SDK ↔ Edge ↔ TrustModel path end to end yourself

*Written 12 Oct 2026. Developer runbook for your own machine; not a QA script. QA tests in the QA or production environment.*

## What exists today (checked 12 Oct)

| Thing | Status | Source |
|---|---|---|
| **Edge test environment** | **None has been set up.** The SDK review used unit tests with a stubbed `fetch`, plus a local *Edge simulator* (Part A). Neither is a real Edge | — |
| Real Edge code | `pdxlab/trustmodel-edge` (public), Python ≥ 3.12, `main` @ `ad7abfa` (9 Oct). `/v1/decide`, `/v1/oauth/token`, enrollment, policy sync and health are **implemented**. Its README still calls `/v1/decide` a "501 stub"; the README is stale | repo `src/edge/routes/*.py` |
| Wiki `/wiki/agp/edge` | **Doesn't run as written:** image `trustmodel/edge:0.1.0` isn't on Docker Hub (404); port `8787` vs the code's default `8080`; env `EDGE_CONTROL_PLANE` / `EDGE_AGENT_SLUG` vs the code's `EDGE_CONTROL_PLANE_URL` / `EDGE_TENANT_ID` | page fetched 12 Oct; `src/edge/config.py` |
| This machine | No Docker, podman, kubectl or helm. **`python3.12` is available** (`~/.local/bin/python3.12`), so Edge can run directly | — |
| **How an agent must call a real Edge** | `POST /v1/decide` requires `Authorization: Bearer <JWT>`. The JWT is minted **by that Edge** at `POST /v1/oauth/token` (`grant_type=client_credentials`, the agent's `client_id` + `client_secret`, scope `govern:enforce`). With no token: **401**. Before enrollment: **503** | `routes/decide.py`, `routes/oauth.py` (TRUS-1270) |
| Which clients Edge accepts | The org's active OAuth clients (the `TM_CLIENT_ID` / `TM_CLIENT_SECRET` from Add to Governance), shipped to Edge on every policy sync | aurora-gateway `edge_control/views.py` (`authorized_clients`) |
| **SDK support for that token** | **Neither SDK fetches it.** Node sends no `Authorization` header to Edge (seen in the simulator log), or the org API key when one is set. So against a real Edge: | code reading; **verify in B6** |
| | Node + API key → 401 → falls back to Aurora (works, but Edge is never used) | |
| | Node, Edge-only → `edge_refused`, never allow | |
| | **Python 3.9.0, Edge-only, `fail_mode="open"` → `allow` on every call** (a 401 is a `TransportError`; this is TRUS-2170) | |

**Bottom line:** today you can test (A) the SDK's behaviour against a simulator, and (B) a real Edge enrolled to the QA environment, called with `curl`. Part B6 then shows that the SDKs can't use that Edge yet. That gap needs a ticket (see the end).

---

## Part A: SDK behaviour against the Edge simulator (5 minutes; only A10 leaves your machine)

The simulator (`trustmodel-sku-e2e/edge_stub/edge_stub.mjs`) answers `POST /v1/decide` however you tell it to. It has no policy and no auth. Use it to check how an SDK **reacts** to each kind of Edge reply.

```bash
cd ~/Workspace/trustmodel-node-sdk && git checkout TRUS-1856-agp-decide-aurora-contract && npm run build
cd ~/Workspace/trustmodel-sku-e2e/edge_stub

# Terminal 1: start the simulator in one mode
EDGE_STUB_MODE=deny node edge_stub.mjs        # modes: deny allow audit 401 403 500 malformed hang

# Terminal 2: one decide() per line  (args: edgeUrl failMode key|nokey)
node edge_probe.mjs http://127.0.0.1:18570 open nokey
```

| # | Simulator mode | Probe args | Expected (PR #1 head `4c15f23`) |
|---|---|---|---|
| A1 | `deny` | `… open nokey` | `DECISION {"verdict":"deny", …, "source":"edge"}` |
| A2 | `audit` | `… open nokey` | `verdict "allow"`, `policy_action "audit"` |
| A3 | `401` | `… open nokey` | `THROWS edge_refused`, never allow |
| A4 | `500` | `… closed nokey` | `THROWS edge_refused` |
| A5 | `malformed` | `… open nokey` | `THROWS edge_refused` |
| A6 | `hang` | `… open nokey` | after 5 s: `verdict "allow"`, `rule_id "fail_open"`, `stale true` (the SDK's own timeout) |
| A7 | simulator **stopped** | `http://127.0.0.1:18570 open nokey` | `fail_open` allow (connection refused = real outage) |
| A8 | simulator stopped | `… closed nokey` | `THROWS edge_unreachable` |
| A9 | any | `http://127.0.0.1:6000 open nokey` (a port `fetch` refuses) | `THROWS edge_unreachable`, never allow |
| A10 | `401` | `… open key` (after `set -a; . ../.env; set +a`). **Calls the TrustModel environment in `.env`**, with a synthetic agent | Edge refuses → **falls back to Aurora** → `source "aurora"` |

Compare with the published 0.3.4 by pointing `NODE_SDK_DIST` at an install of `@trustmodel/sdk@0.3.4`: A3–A5 and A9 return `allow` there.

---

## Part B: a real Edge, enrolled to the QA environment

This is what a customer does: run Edge next to the agent, enroll it with TrustModel, and have the agent ask Edge. Here, Edge runs on your laptop and the control plane is **QA**.

> **QA host:** `https://api-trustmodel.pdxqa.com` (the SDKs' built-in QA URL) is **not the API**; it is a static site (TRUS-1874, checked 12 Oct). Get the QA API host from DevOps and use it wherever this part says `<QA API host>`.

> **Steps marked ⚠ haven't been run by anyone yet.** The code says they should work; record what actually happens. Use synthetic data only; the QA environment stores every decision.

### B1. Prerequisites
- **QA console:** Editor role in your QA org, and your QA org's UUID.
- **Agent credentials:** a governed agent's `TM_CLIENT_ID` / `TM_CLIENT_SECRET` in QA, from Add to Governance → Direct HTTP → Generate Credentials. Edge accepts every active OAuth client in the org.
- **`python3.12`.**

### B2. Install Edge (pinned to the commit checked above)
```bash
mkdir -p ~/edge-test && cd ~/edge-test
~/.local/bin/python3.12 -m venv .venv
.venv/bin/pip install "git+https://github.com/pdxlab/trustmodel-edge@ad7abfa"
# the console entry point is `edge`; it starts the server, so run it only in B4
```

### B3. Get a bootstrap token ⚠
QA console → **Add to Governance** → choose **TrustModel Edge** ("In-VPC Helm chart") → continue to the install step. The wizard calls `POST /api/v1/edge/bootstrap-tokens/` and shows a one-time token. Copy it into your shell; never into a file in a repo.
- **Record:** the screen it appears on, its prefix (the code doesn't fix one; the wiki says `tm-edge-bootstrap-`, the Edge README says `tm-bs-`), and whether the wizard also shows client credentials.

### B4. Run Edge against QA ⚠
```bash
cd ~/edge-test
export EDGE_TENANT_ID="<your QA organization UUID>"        # enrollment resolves the org by UUID
export EDGE_CONTROL_PLANE_URL="<QA API host>"                # not api-trustmodel.pdxqa.com (TRUS-1874)
export EDGE_BOOTSTRAP_TOKEN="<token from B3>"               # dev override; production mounts it as a file
export EDGE_STATE_DIR="$HOME/edge-test/state"               # default /var/lib/trustmodel isn't writable here
export EDGE_HOST=127.0.0.1 EDGE_PORT=8787 EDGE_POLICY_FAIL_MODE=closed   # default host 0.0.0.0 would expose it on your network
.venv/bin/edge
```
In another terminal:
```bash
curl -s localhost:8787/health/live; echo
curl -s localhost:8787/health/ready; echo       # ready = enrolled + policy cache warm
```
**Record:**
- Enrollment succeeds (a log line, and files in `state/`), or the exact error.
- The QA console shows the new Edge instance.

### B5. Agent → Edge: token, then decision ⚠
```bash
set -a; . ~/Workspace/trustmodel-sku-e2e/.env; set +a      # TM_CLIENT_ID / TM_CLIENT_SECRET (QA values)
TOKEN=$(curl -s -X POST localhost:8787/v1/oauth/token \
  -d grant_type=client_credentials -d client_id="$TM_CLIENT_ID" -d client_secret="$TM_CLIENT_SECRET" \
  -d scope=govern:enforce | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

# with the token: a real decision from the QA org's policy
curl -s -X POST localhost:8787/v1/decide -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"tool":"email.send","args":{"recipient_domain":"example.com"},"subject":"synthetic-user-1"}'; echo

# without a token: must be 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST localhost:8787/v1/decide -H 'Content-Type: application/json' -d '{"tool":"email.send"}'
```
**Expected:**
- With the token: `{"verdict": …, "rule_id": …, "stale": false, …}` from QA's policy.
- Without: `401`.
- **Console:** the decision appears in the QA Control Plane → AGP Governance → Live Action Stream (if Edge forwards decisions; record whether it does).

### B6. SDK → real Edge (shows the gap)
```bash
cd ~/Workspace/trustmodel-sku-e2e/edge_stub
node edge_probe.mjs http://localhost:8787 open nokey     # expected today: THROWS edge_refused (Edge 401)
node edge_probe.mjs http://localhost:8787 open key       # expected today: Edge 401 → Aurora answers, source "aurora"

# Edge-only: no API key, so the SDK has no Aurora fallback
cd ~/Workspace/trustmodel-sku-e2e && env -u TRUSTMODEL_API_KEY .venv-chat/bin/python - <<'PY'
from trustmodel import TrustModelClient
d = TrustModelClient(edge_url="http://localhost:8787", fail_mode="open").guardrails.decide(
    tool="email.send", args={}, subject="synthetic-user-1", agent_id="synthetic-dogfood-agent", policy_name="default")
print(d.verdict, d.rule_id, d.stale)     # expected today: allow fail_open True  ← TRUS-2170 with a real Edge
PY
```
**This is the key result to record.** If it matches the expected lines:
- No SDK can get a decision from a real Edge.
- Python Edge-only installs with `fail_mode="open"` are allowing everything.

### B7. Edge outage
Stop Edge (Ctrl+C), then run B6 again. Expected:
- Node `open nokey` → `fail_open` allow (connection refused).
- Node `closed nokey` → `edge_unreachable`.
- Python `open` → `allow` / `fail_open`.

### B8. Clean up
- Stop Edge.
- `rm -rf ~/edge-test/state`.
- In the QA console, remove the test Edge instance and revoke anything B3 issued.
- Unset the exported variables (`unset EDGE_BOOTSTRAP_TOKEN TOKEN`).

---

## What to file after Part B (texts to be drafted once B5–B6 are confirmed)

1. **SDKs can't authenticate to Edge (TRUS-1270).** Both SDKs need the Edge token flow: `client_credentials` at `{edgeUrl}/v1/oauth/token`, cached until shortly before expiry, then `Bearer` on `/v1/decide`. Repos: trustmodel-node-sdk, trustmodel-python-sdk (+ trustmodel-edge docs). Priority High: Edge mode doesn't work from either SDK.
2. **TRUS-2170** gets more serious: with a real Edge, a Python Edge-only `fail_mode="open"` install allows every call. Add the B6 output to the ticket.
3. **Wiki `/wiki/agp/edge` and the trustmodel-edge README are wrong:**
   - the image name (`trustmodel/edge:0.1.0` isn't published)
   - the port (8787 vs the code's 8080 default)
   - the env names
   - the bootstrap-token prefix
   - the README's "501 stub" table
   - no console path given for the bootstrap token

   Owner: docs and Edge.
