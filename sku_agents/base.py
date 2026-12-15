"""Base class for the agents under test.

Each SKU gets its own agent. They are deliberately small but *real*: they do
agent-shaped work (decide, call a tool, emit a trace) so that what the platform
evaluates, monitors, governs and certifies is an actual agent rather than a
fixture. Everything they touch is synthetic -- no customer data, no real vendor
keys, no reachable third-party endpoints.
"""

from __future__ import annotations

import time
import traceback
from abc import ABC, abstractmethod
from contextlib import contextmanager
from typing import Iterator, List, Optional

from harness.result import CellResult, Sku, Status, Transport


class SubjectAgent(ABC):
    """An agent the TrustModel platform is pointed at."""

    #: Stable synthetic identity. Used as agent_id / ANS name across SKUs.
    agent_id: str = "synthetic-demo-agent"
    sku: Sku

    def __init__(self, agent_id: Optional[str] = None) -> None:
        if agent_id:
            self.agent_id = agent_id
        self.cells: List[CellResult] = []

    # -- the agent's own behaviour --------------------------------------

    @abstractmethod
    def act(self, prompt: str) -> str:
        """Do one unit of agent work. Deterministic, offline, no network."""

    # -- the SKU proof ---------------------------------------------------

    @abstractmethod
    def prove(self, transport: Transport) -> None:
        """Exercise this SKU over `transport`, appending CellResults."""

    # -- helpers ---------------------------------------------------------

    @contextmanager
    def cell(
        self,
        test_id: str,
        name: str,
        transport: Transport,
        *,
        owner: Optional[str] = None,
        ticket: Optional[str] = None,
    ) -> Iterator[CellResult]:
        """Run a step and record it, whatever happens.

        A raised exception becomes FAIL with the exception text as detail --
        never a silent skip. The caller may overwrite `status`/`detail` inside
        the block to record a richer outcome.
        """
        result = CellResult(
            test_id=test_id,
            sku=self.sku,
            transport=transport,
            name=name,
            status=Status.FAIL,
            owner=owner,
            ticket=ticket,
        )
        started = time.monotonic()
        try:
            yield result
            if result.status is Status.FAIL and not result.detail:
                # Block completed without setting an outcome -> treat as pass.
                result.status = Status.PASS
        except NotImplementedError as exc:
            result.status = Status.BLOCKED
            result.detail = str(exc)
        except Exception as exc:  # noqa: BLE001 - we want every failure recorded
            result.status = Status.FAIL
            result.detail = f"{type(exc).__name__}: {exc}"
            result.evidence.append(traceback.format_exc(limit=3))
        finally:
            result.duration_s = round(time.monotonic() - started, 3)
            self.cells.append(result)

    def mark_na(self, test_id: str, name: str, transport: Transport, why: str) -> None:
        """Record a cell that does not exist by design. Not a failure."""
        self.cells.append(
            CellResult(
                test_id=test_id,
                sku=self.sku,
                transport=transport,
                name=name,
                status=Status.NA,
                detail=why,
            )
        )
