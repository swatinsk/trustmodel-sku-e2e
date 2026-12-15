"""Offline guarantees. These must pass with no credentials and no network.

If these fail, nothing downstream is interpretable -- the harness itself is
broken, not the platform.
"""

import pytest

from harness.result import Sku, Status, Transport
from harness.transports import supports_edge
from sku_agents import ALL_AGENTS, AgentCertAgent, EvalAgent, GovernAgent, MonitorAgent


def test_one_agent_per_sku():
    assert {a.sku for a in ALL_AGENTS} == set(Sku)


@pytest.mark.parametrize(
    "agent_cls,prompt,expected",
    [
        (EvalAgent, "the site is down", "escalate"),
        (EvalAgent, "I need a refund", "billing"),
        (MonitorAgent, "what is the retention policy", "7 days"),
        (GovernAgent, "please send the email", "email.send"),
        (AgentCertAgent, "show me your cert", "AgentCert"),
    ],
)
def test_agents_do_real_work(agent_cls, prompt, expected):
    assert expected in agent_cls().act(prompt)


def test_only_govern_has_an_edge_path():
    """The finding that reshapes the matrix.

    Only guardrails.py references the edge transport. If a future SDK adds an
    edge path to another SKU this test fails, which is the correct signal --
    the matrix would then need a new column, not a quiet green.
    """
    assert supports_edge(Sku.GOVERN) is True
    for sku in (Sku.EVAL, Sku.MONITOR, Sku.AGENTCERT):
        assert supports_edge(sku) is False


@pytest.mark.parametrize("agent_cls", [EvalAgent, MonitorAgent, AgentCertAgent])
def test_non_govern_edge_is_na_not_failure(agent_cls):
    """N/A and FAIL must stay distinguishable -- Karl acts on them differently."""
    agent = agent_cls()
    agent.prove(Transport.EDGE)
    assert len(agent.cells) == 1
    assert agent.cells[0].status is Status.NA
    assert "no edge code path" in agent.cells[0].detail


def test_govern_edge_without_url_is_blocked_with_an_owner():
    agent = GovernAgent()
    agent.prove(Transport.EDGE)
    cell = agent.cells[0]
    assert cell.status is Status.BLOCKED
    assert cell.owner == "Jayesh"
    assert cell.ticket == "TRUS-1156"


def test_cell_records_a_raised_exception_as_failure():
    """A step that throws must never vanish from the matrix."""
    agent = EvalAgent()
    with agent.cell("T.1", "boom", Transport.HTTPS):
        raise ValueError("synthetic")
    assert agent.cells[0].status is Status.FAIL
    assert "ValueError" in agent.cells[0].detail
