#!/usr/bin/env bash
# Full matrix run. Loads .env if present, then runs the harness.
#
#   ./scripts/run_all.sh               # your local clones (default)
#   ./scripts/run_all.sh --published   # the published PyPI / npm packages
#                                      # (run ./scripts/setup_published.sh once first)
# Any other arguments are passed to harness.runner (e.g. --skip-mcp).
set -uo pipefail
cd "$(dirname "$0")/.."

PUBLISHED=0
ARGS=()
for a in "$@"; do
  if [ "$a" = "--published" ]; then PUBLISHED=1; else ARGS+=("$a"); fi
done

./scripts/check_env.sh || { echo "fix .env first"; exit 2; }
# Only a TM_RUN_ID given on the command line overrides the LOCAL-/PUB- run id. A fixed one in
# .env would make every run overwrite the same report, and a published run overwrite a local one.
CALLER_RUN_ID="${TM_RUN_ID:-}"
[ -f .env ] && set -a && . ./.env && set +a

if [ "$PUBLISHED" = 1 ]; then
  PY=.venv-published/bin/python
  NODE_PKG="$PWD/published/node_modules/@trustmodel/sdk"
  MCP_PKG="$PWD/published/node_modules/@trustmodel/mcp-server"
  if [ ! -x "$PY" ] || [ ! -f "$NODE_PKG/dist/index.js" ] || [ ! -f "$MCP_PKG/bin/trustmodel-mcp.mjs" ]; then
    echo "published SDKs not installed — run ./scripts/setup_published.sh first"; exit 2
  fi
  export TM_NODE_SDK_PATH="file://$NODE_PKG/dist/index.js"
  export TM_MCP_SERVER_DIR="$MCP_PKG"
  export TM_RUN_ID="${CALLER_RUN_ID:-PUB-$(date +%m%d-%H%M)}"
  echo "==> testing PUBLISHED packages"
else
  PY=.venv/bin/python
  [ -x "$PY" ] || PY=python3
  unset TM_NODE_SDK_PATH TM_MCP_SERVER_DIR
  export TM_RUN_ID="${CALLER_RUN_ID:-LOCAL-$(date +%m%d-%H%M)}"
  echo "==> testing LOCAL clones"
fi

$PY -c 'from harness.sources import describe; d = describe(); [print(f"    {k:<7}{v}") for k, v in d.items()]'

echo "==> offline guarantees"
$PY -m pytest -q tests/ || { echo "harness itself is broken - stop"; exit 2; }

echo
echo "==> full matrix"
$PY -m harness.runner ${ARGS[@]+"${ARGS[@]}"}
