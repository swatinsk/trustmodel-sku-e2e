"""Runs every SKU agent over every transport and emits the matrix + EOD report."""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from harness.mcp_client import INACTIVE_TOOLS, SKU_TOOLS, McpError, McpStdioClient
from harness.node_client import node_sdk_version, probe as node_probe
from harness.result import CellResult, RunReport, Sku, Status, Transport
from harness.sources import describe as describe_sources
from harness.transports import sdk_version, supports_edge
from sku_agents import ALL_AGENTS

ORDERED_SKUS = [Sku.EVAL, Sku.MONITOR, Sku.GOVERN, Sku.AGENTCERT]
COLUMNS = [
    ("Py-HTTPS", Transport.HTTPS),
    ("Py-edge", Transport.EDGE),
    ("Node-HTTPS", Transport.NODE_HTTPS),
    ("Node-edge", Transport.NODE_EDGE),
    ("MCP-stdio", Transport.MCP_STDIO),
    ("MCP-HTTPS", Transport.MCP_HTTP),
]


# --------------------------------------------------------------------------
# MCP + the structurally-absent columns
# --------------------------------------------------------------------------

def run_mcp_stdio(report: RunReport, profile: str = "security") -> None:
    """Prove each SKU has its tools exposed over stdio."""
    try:
        with McpStdioClient(profile=profile) as client:
            available = set(client.list_tools())
            for sku in ORDERED_SKUS:
                expected = [t for t in SKU_TOOLS[sku.value] if t not in INACTIVE_TOOLS]
                missing = [t for t in expected if t not in available]
                report.add(
                    CellResult(
                        test_id=f"S5.{ORDERED_SKUS.index(sku) + 3}",
                        sku=sku,
                        transport=Transport.MCP_STDIO,
                        name=f"{sku.value} tools exposed over stdio",
                        status=Status.PASS if not missing else Status.FAIL,
                        detail=(
                            f"{len(expected) - len(missing)}/{len(expected)} present"
                            + (f"; missing={missing}" if missing else "")
                        ),
                    )
                )
    except (McpError, FileNotFoundError, OSError) as exc:
        for sku in ORDERED_SKUS:
            report.add(
                CellResult(
                    test_id="S5.1",
                    sku=sku,
                    transport=Transport.MCP_STDIO,
                    name="MCP stdio handshake",
                    status=Status.FAIL,
                    detail=f"{type(exc).__name__}: {exc}",
                )
            )


def run_node(report: RunReport) -> None:
    """Drive the Node SDK for every SKU over both transports.

    Node has a real edge path -- src/agp/index.ts routes Edge first then falls
    back to Aurora, explicitly "parity with the Python". So unlike the MCP
    column this is genuinely testable, not blocked.
    """
    for sku in ORDERED_SKUS:
        for transport in (Transport.NODE_HTTPS, Transport.NODE_EDGE):
            report.add(node_probe(sku, transport))


def record_mcp_http(report: RunReport) -> None:
    """MCP over streamable-HTTP: blocked, and not ours to fix."""
    for sku in ORDERED_SKUS:
        report.add(
            CellResult(
                test_id="S6.1",
                sku=sku,
                transport=Transport.MCP_HTTP,
                name="Hosted MCP over streamable-HTTP",
                status=Status.BLOCKED,
                detail=(
                    "mcp.trustmodel.ai returns 404 and the server registers only "
                    "StdioServerTransport. Transport unimplemented."
                ),
                owner="Karl",
                ticket="TRUS-1713",
                eta=None,  # never invent an ETA for someone else's ticket
            )
        )


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

def _cell_for(report: RunReport, sku: Sku, transport: Transport) -> Optional[Status]:
    matching = [c for c in report.cells if c.sku is sku and c.transport is transport]
    if not matching:
        return None
    for worst in (Status.FAIL, Status.BLOCKED, Status.NA):
        if any(c.status is worst for c in matching):
            return worst
    return Status.PASS


_GLYPH = {Status.PASS: "PASS", Status.FAIL: "FAIL", Status.BLOCKED: "BLOCK", Status.NA: "N/A"}


def render_matrix(report: RunReport) -> str:
    header = f"{'':<18}" + "".join(f"{name:<12}" for name, _ in COLUMNS)
    lines = [header, "-" * len(header)]
    for sku in ORDERED_SKUS:
        row = f"{sku.value:<18}"
        for _, transport in COLUMNS:
            status = _cell_for(report, sku, transport)
            row += f"{(_GLYPH[status] if status else '--'):<12}"
        lines.append(row)
    return "\n".join(lines)


def render_eod(report: RunReport) -> str:
    """The daily deliverable: matrix + every red cell with owner and ETA."""
    out: List[str] = []
    out.append("TrustModel EOD - SDK + MCP lane")
    out.append(f"Run: {report.run_id}   SDK: {report.sdk_version}   Status: {report.overall()}")
    out.append(f"Base URL: {report.base_url or '(unset)'}   Edge configured: {bool(report.edge_url)}")
    out.append(f"Node SDK: {node_sdk_version() or 'not found'}")
    src = describe_sources()
    out.append(f"Sources: Python {src['python']} | Node {src['node']} | MCP {src['mcp']}")
    out.append("")
    out.append("MATRIX")
    out.append(render_matrix(report))
    out.append("")
    out.append("Legend: PASS ok | FAIL broken | BLOCK someone must fix | N/A path does not exist")
    out.append("")

    reds = report.reds()
    out.append(f"RED CELLS ({len(reds)})")
    if not reds:
        out.append("  none")
    else:
        out.append(f"  {'Cell':<10}{'Test':<8}{'Owner':<10}{'ETA':<14}Ticket")
        for cell in reds:
            out.append(
                f"  {cell.sku.value.split()[0]:<10}{cell.test_id:<8}"
                f"{cell.owner or 'Swati':<10}{cell.eta or '<needed>':<14}"
                f"{cell.ticket or '-'}"
            )
            out.append(f"      {cell.detail[:150]}")
    out.append("")

    nas = [c for c in report.cells if c.status is Status.NA]
    out.append("N/A - STATED SO NOBODY RE-CHASES THEM")
    for cell in nas:
        out.append(f"  {cell.sku.value} x {cell.transport.value}: {cell.detail[:120]}")
    out.append("")
    out.append("Note: this file is generated. Strip nothing else, but do not paste")
    out.append("local paths or key material into the channel.")
    return "\n".join(out)


# --------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the SKU1-4 e2e matrix.")
    parser.add_argument("--skip-cloud", action="store_true",
                        help="Structure only: no network, no credentials.")
    parser.add_argument("--skip-mcp", action="store_true")
    parser.add_argument("--skip-node", action="store_true")
    parser.add_argument("--profile", default="security")
    parser.add_argument("--reports", default="reports")
    args = parser.parse_args(argv)

    report = RunReport.new(sdk_version())

    for agent_cls in ALL_AGENTS:
        agent = agent_cls()
        for transport in (Transport.HTTPS, Transport.EDGE):
            if transport is Transport.EDGE and not supports_edge(agent.sku):
                agent.prove(transport)  # records the N/A with its reason
                continue
            if args.skip_cloud:
                continue
            try:
                agent.prove(transport)
            except Exception as exc:  # noqa: BLE001
                report.add(
                    CellResult(
                        test_id="setup",
                        sku=agent.sku,
                        transport=transport,
                        name="agent setup",
                        status=Status.BLOCKED,
                        detail=f"{type(exc).__name__}: {exc}",
                    )
                )
        for cell in agent.cells:
            report.add(cell)

    if not args.skip_node:
        run_node(report)
    if not args.skip_mcp and not args.skip_cloud:
        run_mcp_stdio(report, profile=args.profile)
    record_mcp_http(report)

    path = report.save(args.reports)
    eod = render_eod(report)
    eod_path = os.path.join(args.reports, f"{report.run_id}-EOD.txt")
    with open(eod_path, "w", encoding="utf-8") as fh:
        fh.write(eod + "\n")

    print(eod)
    print(f"\nJSON: {path}\nEOD:  {eod_path}")
    return 1 if report.overall() == "RED" else 0


if __name__ == "__main__":
    sys.exit(main())
