import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))


def pytest_configure(config):
    config.addinivalue_line("markers", "cloud: needs TRUSTMODEL_API_KEY and network")
    config.addinivalue_line("markers", "edge: needs TRUSTMODEL_EDGE_URL (runbook S3.0)")
    config.addinivalue_line("markers", "mcp: launches the MCP server over stdio")


def pytest_collection_modifyitems(config, items):
    """Skip rather than fail when a credential or dependency is absent.

    A missing key is an operator problem, not a product defect -- reporting it
    as a failure would put a red cell in the matrix that means nothing.
    """
    no_key = not os.environ.get("TRUSTMODEL_API_KEY")
    no_edge = not os.environ.get("TRUSTMODEL_EDGE_URL")
    for item in items:
        if "cloud" in item.keywords and no_key:
            item.add_marker(pytest.mark.skip(reason="TRUSTMODEL_API_KEY not set"))
        if "edge" in item.keywords and no_edge:
            item.add_marker(
                pytest.mark.skip(reason="TRUSTMODEL_EDGE_URL not set - resolve runbook S3.0")
            )


@pytest.fixture(scope="session")
def run_report():
    from harness.result import RunReport
    from harness.transports import sdk_version

    return RunReport.new(sdk_version())
