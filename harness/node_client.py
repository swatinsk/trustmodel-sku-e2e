"""Drives the Node SDK through a small probe script.

The Node SDK is TypeScript, so rather than reimplement its surface we shell
out to `node_probe/probe.mjs`, which exercises one SKU over one transport and
prints a single JSON line. Keeps one source of truth for what "works" means.
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Dict, Optional

from harness.result import CellResult, Sku, Status, Transport

PROBE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "node_probe", "probe.mjs")

#: SKU -> the probe's argument name.
_SKU_ARG = {
    Sku.EVAL: "eval",
    Sku.MONITOR: "monitor",
    Sku.GOVERN: "govern",
    Sku.AGENTCERT: "agentcert",
}

_STATUS = {
    "PASS": Status.PASS,
    "FAIL": Status.FAIL,
    "BLOCKED": Status.BLOCKED,
    "N/A": Status.NA,
}

#: Test ids matching the runbook's S9 suite.
_TEST_ID = {
    Sku.EVAL: "S9.1",
    Sku.MONITOR: "S9.2",
    Sku.GOVERN: "S9.3",
    Sku.AGENTCERT: "S9.4",
}


def probe(sku: Sku, transport: Transport, timeout: float = 120.0) -> CellResult:
    """Run one Node cell. Never raises -- every outcome becomes a CellResult."""
    arg_transport = (
        "edge" if transport in (Transport.EDGE, Transport.NODE_EDGE) else "https"
    )
    cell = CellResult(
        test_id=_TEST_ID[sku],
        sku=sku,
        transport=transport,
        name=f"Node SDK: {sku.value} over {arg_transport}",
        status=Status.FAIL,
    )
    if not os.path.exists(PROBE):
        cell.status = Status.BLOCKED
        cell.detail = f"probe script missing at {PROBE}"
        return cell

    try:
        completed = subprocess.run(
            ["node", PROBE, _SKU_ARG[sku], arg_transport],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=os.environ.copy(),
        )
    except FileNotFoundError:
        cell.status = Status.BLOCKED
        cell.detail = "`node` is not on PATH. Node >= 22.12 is required."
        return cell
    except subprocess.TimeoutExpired:
        cell.status = Status.FAIL
        cell.detail = f"probe timed out after {timeout}s"
        return cell

    line = (completed.stdout or "").strip().splitlines()
    if not line:
        cell.status = Status.FAIL
        cell.detail = f"probe printed nothing. stderr: {(completed.stderr or '')[:200]}"
        return cell

    try:
        payload: Dict = json.loads(line[-1])
    except json.JSONDecodeError:
        cell.status = Status.FAIL
        cell.detail = f"probe output was not JSON: {line[-1][:200]}"
        return cell

    cell.status = _STATUS.get(payload.get("status", ""), Status.FAIL)
    cell.detail = payload.get("detail", "")
    cell.owner = payload.get("owner")
    cell.ticket = payload.get("ticket")
    cell.observed_source = payload.get("observed_source")
    return cell


def node_sdk_version() -> Optional[str]:
    # Read the version of the SDK the probe actually loads (TM_NODE_SDK_PATH, if set),
    # not always the local clone — otherwise a published run is labelled with the
    # clone's version.
    from harness.sources import node_sdk_dir

    path = os.path.join(node_sdk_dir(), "package.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh).get("version")
    except (OSError, json.JSONDecodeError):
        return None
