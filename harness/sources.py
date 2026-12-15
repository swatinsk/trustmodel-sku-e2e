"""Which copy of each SDK this run is exercising: your local clone or the published package.

The matrix is only meaningful if you know what it ran against. A run against your clone
proves your branch works; a run against the published packages proves what customers get.
The EOD header prints both, so a report can't silently describe the wrong code.

Switches (set by `scripts/run_all.sh --published`, or by hand):
  Python  — whichever `trustmodel` the interpreter imports (.venv = local editable clone,
            .venv-published = PyPI).
  Node    — TM_NODE_SDK_PATH: file:// URL of a built dist/index.js. Unset = local clone.
  MCP     — TM_MCP_SERVER_DIR: directory containing bin/trustmodel-mcp.mjs. Unset = local clone.
"""

from __future__ import annotations

import json
import os
from typing import Dict, Optional
from urllib.parse import urlparse, unquote

WORKSPACE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOCAL_NODE_SDK = os.path.join(WORKSPACE, "trustmodel-node-sdk")
LOCAL_MCP_SERVER = os.path.join(WORKSPACE, "trustmodel-mcp-server")


def _read_version(package_json: str) -> Optional[str]:
    try:
        with open(package_json, encoding="utf-8") as fh:
            return json.load(fh).get("version")
    except (OSError, json.JSONDecodeError):
        return None


def _kind(path: str, local_root: str) -> str:
    return "local clone" if os.path.realpath(path).startswith(os.path.realpath(local_root)) else "published"


def node_sdk_dir() -> str:
    """Package root of the Node SDK the probe will import (the dir holding package.json)."""
    override = os.environ.get("TM_NODE_SDK_PATH")
    if not override:
        return LOCAL_NODE_SDK
    path = unquote(urlparse(override).path) if override.startswith("file:") else override
    # .../<pkg>/dist/index.js -> .../<pkg>
    return os.path.dirname(os.path.dirname(os.path.abspath(path)))


def mcp_server_dir() -> str:
    return os.environ.get("TM_MCP_SERVER_DIR") or LOCAL_MCP_SERVER


def describe() -> Dict[str, str]:
    """One line per SDK: version + whether it's the local clone or a published package."""
    out: Dict[str, str] = {}
    try:
        import trustmodel  # noqa: WPS433 — import is the point: this is what the run uses

        py_file = os.path.realpath(getattr(trustmodel, "__file__", "") or "")
        py_kind = "local clone" if "trustmodel-python-sdk" in py_file else "published"
        out["python"] = f"{getattr(trustmodel, '__version__', '?')} ({py_kind})"
    except Exception as exc:  # noqa: BLE001
        out["python"] = f"not importable ({type(exc).__name__})"
    nd = node_sdk_dir()
    out["node"] = f"{_read_version(os.path.join(nd, 'package.json')) or 'not found'} ({_kind(nd, LOCAL_NODE_SDK)})"
    md = mcp_server_dir()
    out["mcp"] = f"{_read_version(os.path.join(md, 'package.json')) or 'not found'} ({_kind(md, LOCAL_MCP_SERVER)})"
    return out
