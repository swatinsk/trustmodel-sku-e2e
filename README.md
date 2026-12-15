# trustmodel-sku-e2e

A test system that proves **SKU1 → SKU4 end to end** through the Python SDK and
the MCP server, over **edge and HTTPS**, with **eval-engine → OTel** export.

Built for the Sept 28 – Oct 2 conference sprint. One agent under test per SKU,
a harness that drives each over every transport, and a generated matrix + EOD
report — which is the sprint's P0 daily deliverable.

---

## Read this first: the matrix cannot go all-green

Not because anything is broken. **Three of its cells describe a transport the
SDK does not implement.**

Grepping the SDK, `edge` appears in exactly two endpoint modules —
`endpoints/guardrails.py` and `endpoints/_runtime_transport.py`. The count in
`evaluations.py`, `agentic.py` and `agentcert.py` is **zero**.

| SKU | Edge path in the SDK? |
|---|---|
| SKU1 Eval | no — Aurora HTTPS only |
| SKU2 Monitor | no — Aurora HTTPS only |
| **SKU3 Govern** | **yes** — `decide()` tries Edge, falls back to Aurora |
| SKU4 AgentCert | no — Aurora HTTPS only |

So `{eval, monitor, govern, agentcert} × {edge, HTTPS}` has three cells that
are **N/A by architecture, not red**. This harness reports them that way, with
the reason attached. Mark them red and someone burns demo-week hours hunting a
defect that does not exist; mark them green and you are claiming a code path
that is not there.

`tests/test_agents_offline.py::test_only_govern_has_an_edge_path` pins this. If
a future SDK adds an edge path to another SKU, that test fails — which is the
correct signal to add a column, not to quietly go green.

---

## Local clones or published packages

The same matrix runs against your **local SDK clones** (default, proves your branch) or the
**published PyPI / npm packages** (proves what customers install):

```bash
./scripts/setup_published.sh          # once; pin with PY_VERSION= NODE_VERSION= MCP_VERSION=
./scripts/run_all.sh                  # local clones   -> reports/LOCAL-MMDD-HHMM*
./scripts/run_all.sh --published      # published pkgs -> reports/PUB-MMDD-HHMM*
```

The script prints which copy of each SDK it loaded, and the EOD header repeats it on its
`Sources:` line. `harness/sources.py` documents the switches: Python is whichever
`trustmodel` the venv imports (`.venv` vs `.venv-published`), Node uses `TM_NODE_SDK_PATH`,
MCP uses `TM_MCP_SERVER_DIR`. Rebuild `../trustmodel-node-sdk` (`npm run build`) after
switching branches; the local Node lane imports its `dist/`.

A `TM_RUN_ID` in `.env` is ignored by `run_all.sh`; pass it on the command line to override.

For checking each SKU's results in the TrustModel web app, see the QA guide
"Agent to UI: end-to-end testing".

## Layout

```
sku_agents/      one agent under test per SKU
  base.py        SubjectAgent — records every step as a matrix cell
  sku1_eval.py       triage agent    -> evaluation engine
  sku2_monitor.py    research agent  -> OTel export
  sku3_govern.py     outreach agent  -> guardrails, EDGE + HTTPS
  sku4_agentcert.py  certified agent -> issue / verify
node_probe/
  probe.mjs      drives the Node SDK, emits one JSON line per cell
harness/
  result.py      Status / CellResult / RunReport  (PASS FAIL BLOCKED N/A)
  transports.py  client construction per transport; supports_edge()
  mcp_client.py  dependency-free MCP stdio driver
  node_client.py bridge to node_probe/probe.mjs
  runner.py      runs everything, renders matrix + EOD
tests/           offline guarantees — no credentials, no network
scripts/run_all.sh
reports/         generated JSON + EOD text, git-ignored
```

The agents are small but **real**: they classify, look things up, request tool
calls and present credentials, so what the platform evaluates is an actual
agent rather than a fixture. Everything they touch is synthetic — no customer
data, no real vendor keys, no reachable third-party endpoints.

---

## Setup

```bash
cd ~/Workspace/trustmodel-sku-e2e
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# test the SDK that ships, not whatever is on PyPI
.venv/bin/pip install -e ../trustmodel-python-sdk

# the Node SDK must be built before its cells can run
( cd ../trustmodel-node-sdk && npm ci && npm run build )

cp .env.example .env     # then fill it in — never commit the filled copy
```

> The globally installed SDK on this machine is **3.6.0** while the repo is at
> 3.7.0. Always record which version a run tested — the EOD report does this
> for you. "The matrix was green" means nothing without saying green on *what*.

---

## Running

```bash
# 1. Offline first. If these fail, the harness is broken and nothing
#    downstream is interpretable. No credentials needed.
.venv/bin/python -m pytest -q

# 2. Structure-only dry run — no network, no key. Shows the shape.
.venv/bin/python -m harness.runner --skip-cloud

# 3. The real run.
./scripts/run_all.sh
```

Outputs land in `reports/`: `<run-id>.json` (machine-readable) and
`<run-id>-EOD.txt` (paste-ready for Karl).

Exit code is `1` only when something genuinely **FAILED**. `BLOCKED` exits `0`
because it is someone else's fix, not a broken build.

---

## The four outcomes

| Status | Means | Who acts |
|---|---|---|
| `PASS` | Worked | — |
| `FAIL` | Should work, does not | You |
| `BLOCKED` | Real path, not built or not reachable | Named owner + ticket |
| `N/A` | Path does not exist by design, or is not built at all | Nobody — decision, not defect |

**`BLOCKED` and `N/A` are deliberately distinct.** Karl acts on them
differently, and collapsing them is how a demo-week report misleads.

The harness **never invents an ETA** for someone else's ticket — blocked cells
print `<needed>` until you chase the owner. There is a test enforcing that
(`test_blocked_cells_never_carry_an_invented_eta`), because a fabricated ETA is
worse than a blank one.

---

## Known state as of 29 Sept

| Cell | Status | Owner | Ticket |
|---|---|---|---|
| MCP × HTTPS (all 4 SKUs) | `BLOCKED` | Karl | TRUS-1713 — `mcp.trustmodel.ai` 404s; the server registers only `StdioServerTransport` |
| SKU3 × edge | `BLOCKED` until resolved | Jayesh | TRUS-1156 — which edge is the demo edge? See runbook S3.0 |
| Node × AgentCert | `N/A` | — | `@trustmodel/sdk` 0.3.4 has no AgentCert surface; `src/endpoints/` is evaluations, agentic, credits |
| Eval/Monitor/AgentCert × edge | `N/A` | — | Architectural; see above |

Set `TRUSTMODEL_EDGE_URL` only once someone has confirmed what it points at. A
green edge column measured against the wrong edge is worse than a red one.

---

## The Node SDK

`@trustmodel/sdk` **0.3.4**, at `../trustmodel-node-sdk`. It covers three of the
four SKUs and — unlike what a first glance suggests — it **does** have a real
edge path: `src/agp/index.ts` routes Edge first then falls back to Aurora,
commented as "parity with the Python".

| SKU | Node surface | Edge path |
|---|---|---|
| SKU1 Eval | `client.evaluations` | no |
| SKU2 Monitor | `client.agentic` + `telemetry/autoInit` | no |
| SKU3 Govern | `client.agp.decide()` | **yes** |
| SKU4 AgentCert | **absent** | — |

Build it before running Node cells: `npm ci && npm run build` in that repo.
Without `dist/`, every Node cell reports BLOCKED with that instruction.

### Three parity gaps worth raising

Read from source in both repos. None is fixed here — this harness only reports them.

**1. `Decision.source` is missing in Node.** Python's `Decision` declares
`source: str` (`"edge"` or `"aurora"`) — the only field that says which
transport answered. Node's `Decision` interface declares `verdict`, `rule_id`,
`reason`, `redactions` and an index signature, but **no `source`**. So on Node
you cannot tell an edge-served decision from an Aurora fallback. The probe
reports `source=(not reported)` rather than pretending.

**2. The verdict vocabularies disagree — three ways.**

| Source | Declared verdicts |
|---|---|
| Python `Decision` | `allow`, `deny`, `redact` |
| Node `Decision` | `allow`, `block`, `challenge`, `string` |
| Gateway `_RESTRICTIVE_ACTIONS` (`agt_adapter/views.py:1218`) | `deny`, `block`, `redact` |

No two agree. A caller switching on `verdict` behaves differently depending on
which SDK it uses. Node's `| string` escape hatch means TypeScript compiles
either way, which hides it. This is the same class of defect TRUS-1926 closed
for `EvaluationStatus` — enum parity between gateway and SDK — on a different
field. **Needs a definitive answer from the gateway's response path**; I read
the restrictive-action set, not the serializer that emits the verdict.

**3. Node skips Aurora when failing open.** The orderings differ:

```
Python   edge fails -> try Aurora -> if that also fails -> fail_mode decides
Node     edge fails -> if failMode === "open" -> return allow IMMEDIATELY
                                                 (Aurora never consulted)
```

Both default to `closed`, so this only bites when someone opts into open — but
that is exactly when a surprise is least welcome. On Node with `failMode:
"open"`, a transient edge blip becomes an unconditional allow while a perfectly
healthy Aurora sits unused.

Also: Node's `decide()` body sends `tool`, `args`, `subject`, `agent_id`,
`policy_name` — it has no `subject_attrs` at all, so attribute-based policies
cannot be expressed through it.

---

## Two tests that are security checks, not smoke tests

**`S3.4` — dead edge must not fail open.** An unreachable edge with a key must
fall back to Aurora; with *no* credentials it must **raise**, not return
"allow". If it returns allow, the governance plane fails open — escalate to
Karl as a security finding, not a flaky test.

**`S2.1` — `auto_init()` returning an empty list is a failure.** It swallows its
own errors by design, so "no exception" proves nothing. The test asserts on the
returned instrumentor list instead.

---

## Mutation evidence

Every claim above is pinned by a test that was checked against a mutant rather
than assumed to be armed:

| Mutant | Result |
|---|---|
| `supports_edge()` returns `True` for every SKU | **KILLED** — `test_only_govern_has_an_edge_path` |
| Blocked MCP cell carries a made-up ETA (`"Wed EOD"`) | **KILLED** — 2 tests |
| `N/A` counts toward a red run | **KILLED** — 2 tests |
| Node probe claims an AgentCert surface exists | **KILLED** — 2 tests |
| `NODE_EDGE` maps to the https probe arg | **KILLED** — 2 tests |

Baseline: **24 passed**, offline, in under a second.

---

## Extending it

Add a SKU: subclass `SubjectAgent`, implement `act()` and `prove()`, register in
`sku_agents/__init__.py`. Use `self.cell(...)` for anything that can fail and
`self.mark_na(...)` for a path that does not exist — never let a step vanish
silently from the matrix.

Cross-check before trusting a green: **the same backend answered through two
clients should give the same answer.** `S5.6` compares MCP `agentcert_verify`
against Python `agentcert.verify` for exactly this reason. A mismatch is a real
finding.
