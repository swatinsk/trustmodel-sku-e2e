#!/usr/bin/env bash
# Install the PUBLISHED SDKs side by side with your local clones, so the same matrix can
# run against what customers get (PyPI / npm) instead of your branch.
#
#   ./scripts/setup_published.sh                  # latest published versions
#   PY_VERSION=3.7.0 NODE_VERSION=0.3.4 MCP_VERSION=0.2.1 ./scripts/setup_published.sh
#
# Creates (both gitignored, both disposable):
#   .venv-published/   Python venv with `trustmodel` from PyPI (not your clone)
#   published/         npm folder with @trustmodel/sdk and @trustmodel/mcp-server
set -euo pipefail
cd "$(dirname "$0")/.."

PY_SPEC="trustmodel[telemetry]${PY_VERSION:+==$PY_VERSION}"
NODE_SPEC="@trustmodel/sdk${NODE_VERSION:+@$NODE_VERSION}"
MCP_SPEC="@trustmodel/mcp-server${MCP_VERSION:+@$MCP_VERSION}"

echo "==> Python: $PY_SPEC into .venv-published"
python3 -m venv .venv-published
.venv-published/bin/pip install -q --upgrade pip
.venv-published/bin/pip install -q "$PY_SPEC" "pytest>=7.4"
# Anthropic client for the SKU2 instrumented call, same as the local venv.
.venv/bin/pip freeze 2>/dev/null | grep -iE '^anthropic==' | xargs -r .venv-published/bin/pip install -q

echo "==> Node: $NODE_SPEC and $MCP_SPEC into published/"
mkdir -p published
( cd published && [ -f package.json ] || npm init -y >/dev/null )
( cd published && npm install --silent --no-audit --no-fund "$NODE_SPEC" "$MCP_SPEC" )

echo
echo "Installed:"
echo "  python  $(.venv-published/bin/python -c 'import trustmodel; print(trustmodel.__version__)')"
echo "  node    $(node -p "require('./published/node_modules/@trustmodel/sdk/package.json').version")"
echo "  mcp     $(node -p "require('./published/node_modules/@trustmodel/mcp-server/package.json').version")"
echo
echo "Run the matrix against them:  ./scripts/run_all.sh --published"
