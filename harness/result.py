"""Cell outcomes for the SKU x transport matrix.

The sprint's daily deliverable is a green/red matrix. Four outcomes, not two,
because the sprint plan's matrix contains cells that describe transports the
SDK does not implement -- reporting those red sends someone chasing a defect
that does not exist.
"""

from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    #: Should work, does not, someone must fix it. Carries an owner + ETA.
    BLOCKED = "BLOCKED"
    #: The path does not exist by design or is not built. Not a defect.
    NA = "N/A"

    @property
    def glyph(self) -> str:
        return {
            Status.PASS: "green",
            Status.FAIL: "red",
            Status.BLOCKED: "red",
            Status.NA: "n/a",
        }[self]


class Sku(str, Enum):
    EVAL = "SKU1 Eval"
    MONITOR = "SKU2 Monitor"
    GOVERN = "SKU3 Govern"
    AGENTCERT = "SKU4 AgentCert"


class Transport(str, Enum):
    HTTPS = "https"
    EDGE = "edge"
    MCP_STDIO = "mcp-stdio"
    MCP_HTTP = "mcp-https"
    NODE_HTTPS = "node-https"
    NODE_EDGE = "node-edge"


@dataclass
class CellResult:
    """One cell of the matrix, traceable back to a runbook test id."""

    test_id: str
    sku: Sku
    transport: Transport
    name: str
    status: Status
    detail: str = ""
    #: Only meaningful for BLOCKED/FAIL. Never invent an ETA for someone
    #: else's ticket -- leave it None and chase it.
    owner: Optional[str] = None
    eta: Optional[str] = None
    ticket: Optional[str] = None
    evidence: List[str] = field(default_factory=list)
    duration_s: Optional[float] = None
    #: Where the SDK says the call was actually served from. For SKU3 this is
    #: the only field that proves which transport ran.
    observed_source: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["sku"] = self.sku.value
        d["transport"] = self.transport.value
        d["status"] = self.status.value
        return d


@dataclass
class RunReport:
    run_id: str
    started_at: str
    sdk_version: str = "unknown"
    base_url: str = ""
    edge_url: Optional[str] = None
    cells: List[CellResult] = field(default_factory=list)

    @classmethod
    def new(cls, sdk_version: str = "unknown") -> "RunReport":
        return cls(
            run_id=os.environ.get(
                "TM_RUN_ID", datetime.now(timezone.utc).strftime("run-%Y%m%d-%H%M")
            ),
            started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            sdk_version=sdk_version,
            base_url=os.environ.get("TRUSTMODEL_BASE_URL", ""),
            edge_url=os.environ.get("TRUSTMODEL_EDGE_URL"),
        )

    def add(self, cell: CellResult) -> None:
        self.cells.append(cell)

    # -- derived views ---------------------------------------------------

    def reds(self) -> List[CellResult]:
        return [c for c in self.cells if c.status in (Status.FAIL, Status.BLOCKED)]

    def counts(self) -> Dict[str, int]:
        out = {s.value: 0 for s in Status}
        for c in self.cells:
            out[c.status.value] += 1
        return out

    def overall(self) -> str:
        """Traffic light for the EOD header."""
        if any(c.status is Status.FAIL for c in self.cells):
            return "RED"
        if any(c.status is Status.BLOCKED for c in self.cells):
            return "AMBER"
        return "GREEN"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "started_at": self.started_at,
            "sdk_version": self.sdk_version,
            "base_url": self.base_url,
            "edge_configured": bool(self.edge_url),
            "python": platform.python_version(),
            "overall": self.overall(),
            "counts": self.counts(),
            "cells": [c.to_dict() for c in self.cells],
        }

    def save(self, directory: str = "reports") -> str:
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"{self.run_id}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)
        return path
