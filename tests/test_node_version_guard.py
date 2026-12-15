"""The first real run lost all four MCP cells to a Node-version mismatch that
surfaced only as 'server closed stdout during initialize'. These pin the
legible message that replaced it."""

import pytest

from harness.mcp_client import MIN_NODE, check_node_version, node_version


def test_node_is_new_enough_for_the_mcp_server():
    found = node_version()
    assert found is not None, "`node` is not on PATH"
    assert found >= MIN_NODE, (
        f"node {found} < {MIN_NODE}; run `nvm use` in this repo (.nvmrc pins 22)"
    )


def test_guard_names_the_fix_not_just_the_problem(monkeypatch):
    monkeypatch.setattr("harness.mcp_client.node_version", lambda: (20, 20, 2))
    with pytest.raises(Exception) as excinfo:
        check_node_version()
    message = str(excinfo.value)
    assert "20.20.2" in message and "22.12" in message
    assert "nvm" in message  # tells the operator what to actually do
