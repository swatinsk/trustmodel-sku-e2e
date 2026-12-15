"""Minimal MCP stdio driver.

Speaks just enough of the protocol to prove the SKU surfaces: initialize,
tools/list, tools/call. Deliberately dependency-free -- adding an MCP client
library during a demo freeze is not worth the risk.

The streamable-HTTP transport is not covered here because the server does not
implement it: `src/index.ts` registers only `StdioServerTransport`, and
`mcp.trustmodel.ai` returns 404. That is TRUS-1713 (owner Karl, unstarted).
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = "2024-11-05"

#: The MCP server's own floor. Running under anything lower makes it exit
#: during startup, which surfaces as an opaque "server closed stdout during
#: initialize" -- so check first and say what is actually wrong.
MIN_NODE = (22, 12, 0)


class McpError(RuntimeError):
    pass


def node_version() -> Optional[tuple]:
    """(major, minor, patch) of whatever `node` resolves to, or None."""
    try:
        out = subprocess.run(
            ["node", "-v"], capture_output=True, text=True, timeout=15
        ).stdout.strip()
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    try:
        return tuple(int(p) for p in out.lstrip("v").split(".")[:3])
    except ValueError:
        return None


def check_node_version() -> None:
    """Raise with the actual fix if `node` is too old.

    The first real matrix run lost all four MCP cells to this, reported only
    as a closed stdout. Checking up front turns it into one legible line.
    """
    found = node_version()
    if found is None:
        raise McpError("`node` is not on PATH. Node >= 22.12 is required.")
    if found < MIN_NODE:
        want = ".".join(str(p) for p in MIN_NODE)
        have = ".".join(str(p) for p in found)
        raise McpError(
            f"node {have} is too old for the MCP server (needs >= {want}). "
            "This repo pins it in .nvmrc -- run `nvm use` here, or "
            "`nvm alias default 22` to fix it for every shell."
        )


class McpStdioClient:
    """Launches the MCP server as a subprocess and talks JSON-RPC over stdio."""

    def __init__(
        self,
        server_dir: Optional[str] = None,
        profile: str = "security",
        env: Optional[Dict[str, str]] = None,
        timeout: float = 60.0,
    ) -> None:
        # TM_MCP_SERVER_DIR switches to a published package (see harness/sources.py).
        from harness.sources import mcp_server_dir

        self.server_dir = server_dir or mcp_server_dir()
        self.profile = profile
        self.timeout = timeout
        self._proc: Optional[subprocess.Popen] = None
        self._next_id = 0
        self._env = {**os.environ, "TRUSTMODEL_PROFILE": profile, **(env or {})}

    # -- lifecycle -------------------------------------------------------

    def __enter__(self) -> "McpStdioClient":
        check_node_version()
        entry = os.path.join(self.server_dir, "bin", "trustmodel-mcp.mjs")
        if not os.path.exists(entry):
            raise McpError(
                f"MCP entrypoint not found at {entry}. Run `npm run build` in "
                "the mcp-server repo first."
            )
        self._proc = subprocess.Popen(
            ["node", entry],
            cwd=self.server_dir,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self._env,
            text=True,
            bufsize=1,
        )
        self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "sku-e2e", "version": "1.0.0"},
            },
        )
        self._notify("notifications/initialized", {})
        return self

    def __exit__(self, *exc_info: Any) -> None:
        if self._proc:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=10)
            except Exception:  # noqa: BLE001 - best-effort teardown
                self._proc.kill()

    # -- transport -------------------------------------------------------

    def _send(self, payload: Dict[str, Any]) -> None:
        assert self._proc and self._proc.stdin
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()

    def _notify(self, method: str, params: Dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        assert self._proc and self._proc.stdout
        self._next_id += 1
        request_id = self._next_id
        self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        while True:
            line = self._proc.stdout.readline()
            if not line:
                stderr = self._proc.stderr.read() if self._proc.stderr else ""
                raise McpError(f"server closed stdout during {method}. stderr:\n{stderr}")
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue  # server log noise on stdout; ignore
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise McpError(f"{method} failed: {message['error']}")
            return message.get("result", {})

    # -- API -------------------------------------------------------------

    def list_tools(self) -> List[str]:
        result = self._request("tools/list", {})
        return [t["name"] for t in result.get("tools", [])]

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return self._request("tools/call", {"name": name, "arguments": arguments})


#: Tool -> SKU map, taken from the registered list in src/index.ts.
#: trustmodel_evaluate_cots and trustmodel_evaluate_mcp_server are deliberately
#: NOT registered (backend endpoints missing) -- never report them as red.
SKU_TOOLS = {
    "SKU1 Eval": ["trustmodel_evaluate_local", "trustmodel_evaluate", "trustmodel_score"],
    "SKU2 Monitor": [
        "trustmodel_trace_start",
        "trustmodel_trace_step",
        "trustmodel_trace_finalize",
        "trustmodel_upload_trace",
    ],
    "SKU3 Govern": ["trustmodel_govern", "trustmodel_guardrails_check"],
    "SKU4 AgentCert": ["agentcert_issue", "agentcert_verify"],
}

INACTIVE_TOOLS = {"trustmodel_evaluate_cots", "trustmodel_evaluate_mcp_server"}
