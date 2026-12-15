"""The EOD report is a deliverable -- these pin its contract."""

from harness.result import CellResult, RunReport, Sku, Status, Transport
from harness.runner import record_mcp_http, render_eod, render_matrix


def _report():
    r = RunReport.new("3.7.0")
    r.add(CellResult("S1.1", Sku.EVAL, Transport.HTTPS, "ok", Status.PASS))
    r.add(CellResult("S1.e", Sku.EVAL, Transport.EDGE, "na", Status.NA,
                     detail="no edge code path"))
    return r


def test_blocked_cells_never_carry_an_invented_eta():
    r = _report()
    record_mcp_http(r)
    blocked = [c for c in r.cells if c.status is Status.BLOCKED]
    assert blocked, "expected the MCP-HTTPS column to be blocked"
    for cell in blocked:
        assert cell.owner == "Karl"
        assert cell.ticket == "TRUS-1713"
        assert cell.eta is None  # must be chased, never fabricated


def test_na_does_not_make_the_run_red():
    r = _report()
    assert r.overall() == "GREEN"


def test_blocked_is_amber_and_fail_is_red():
    r = _report()
    record_mcp_http(r)
    assert r.overall() == "AMBER"
    r.add(CellResult("X", Sku.EVAL, Transport.HTTPS, "broken", Status.FAIL))
    assert r.overall() == "RED"


def test_eod_lists_every_red_cell_with_an_owner():
    r = _report()
    record_mcp_http(r)
    text = render_eod(r)
    assert "RED CELLS (4)" in text
    assert "Karl" in text and "TRUS-1713" in text
    assert "<needed>" in text          # ETA placeholder, not a guess
    assert "N/A - STATED SO NOBODY RE-CHASES THEM" in text


def test_matrix_has_a_row_per_sku():
    r = _report()
    rendered = render_matrix(r)
    for sku in Sku:
        assert sku.value in rendered
