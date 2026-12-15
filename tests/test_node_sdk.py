"""Node SDK parity guarantees. Offline -- no credentials, no network.

These pin the three places the Node SDK diverges from Python. Each was read
from source in both repos, not assumed from the package description.
"""

import pytest

from harness.node_client import node_sdk_version, probe
from harness.result import Sku, Status, Transport


def test_node_sdk_is_present_and_built():
    version = node_sdk_version()
    assert version, "trustmodel-node-sdk not found beside this repo"
    cell = probe(Sku.AGENTCERT, Transport.NODE_HTTPS)
    assert "cannot import" not in cell.detail, (
        "the Node SDK is not built. Run `npm ci && npm run build` in "
        "trustmodel-node-sdk."
    )


def test_node_has_no_agentcert_surface():
    """SKU4 is absent from Node: src/endpoints/ has only evaluations,
    agentic and credits. Reported N/A, never red -- nothing is broken, the
    capability simply is not implemented."""
    for transport in (Transport.NODE_HTTPS, Transport.NODE_EDGE):
        cell = probe(Sku.AGENTCERT, transport)
        assert cell.status is Status.NA
        assert "no AgentCert surface" in cell.detail


@pytest.mark.parametrize("sku", [Sku.EVAL, Sku.MONITOR])
def test_node_non_govern_edge_is_na(sku):
    """Same shape as Python: only the govern endpoint has an edge path."""
    cell = probe(sku, Transport.NODE_EDGE)
    assert cell.status is Status.NA
    assert "no edge path" in cell.detail


def test_structural_facts_do_not_depend_on_credentials():
    """N/A is a fact about the code, so it must report on an unconfigured
    machine rather than hiding behind 'no API key'."""
    cell = probe(Sku.AGENTCERT, Transport.NODE_HTTPS)
    assert cell.status is Status.NA
    assert "API_KEY" not in cell.detail


def test_govern_is_the_only_two_transport_sku_in_node():
    """Govern must NOT report N/A on edge -- Node's agp.decide() really does
    route Edge first. If this starts returning N/A, the edge path was removed."""
    cell = probe(Sku.GOVERN, Transport.NODE_EDGE)
    assert cell.status is not Status.NA


def test_probe_never_raises_on_a_bad_sku(monkeypatch):
    """A broken probe must become a recorded cell, never an exception that
    silently drops a column from the matrix."""
    monkeypatch.setenv("TM_NODE_SDK_PATH", "/nonexistent/sdk.js")
    cell = probe(Sku.GOVERN, Transport.NODE_HTTPS)
    assert cell.status in (Status.BLOCKED, Status.FAIL)
    assert cell.detail
