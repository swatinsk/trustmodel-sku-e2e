"""Client construction per transport.

Read this before using it: **the edge transport is not general-purpose.**

Grepping the SDK, `edge` appears in exactly two endpoint modules --
`endpoints/guardrails.py` and `endpoints/_runtime_transport.py`. The count in
`evaluations.py`, `agentic.py` and `agentcert.py` is zero. So only
`guardrails.decide()` (SKU3) has two transports; SKU1, SKU2 and SKU4 reach
Aurora over HTTPS and have no edge path at all.

That is why `supports_edge()` exists: the runner marks the three non-govern
edge cells `N/A` rather than red, so nobody spends the demo window hunting a
defect that is really an architectural fact.
"""

from __future__ import annotations

import os
from typing import Optional

from harness.result import Sku

DEFAULT_BASE_URL = "https://api.trustmodel.ai"


class MissingCredential(RuntimeError):
    """Raised when a required env var is absent, with the fix in the message."""


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise MissingCredential(
            f"{name} is not set. Export it first:\n"
            f"    export {name}='...'\n"
            "Use a non-production key. Never a customer's."
        )
    return value


def api_key() -> str:
    return _require("TRUSTMODEL_API_KEY")


def base_url() -> str:
    return os.environ.get("TRUSTMODEL_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def organization_id() -> Optional[str]:
    """Aurora requires ``X-Organization-ID`` on several endpoints.

    The SDK sets the header when the client is given ``organization_id`` (or
    ``TRUSTMODEL_ORGANIZATION_ID``). Omitting it produced a 400
    ``organization_required`` on the guardrails path in the first real run --
    an operator gap, not an SDK defect.
    """
    return os.environ.get("TRUSTMODEL_ORGANIZATION_ID") or None


def edge_url() -> Optional[str]:
    """The edge sidecar URL, if one is configured.

    Unresolved as of this sprint: the SDK documents this as a sidecar
    (``http://trustmodel-edge.default.svc.cluster.local:8080``) whose build
    ticket TRUS-1156 is unstarted, while the AgentFoundry brief describes an
    "AGP Edge" that auto-installs. Confirm which one this points at before
    reporting the edge column green -- see runbook test S3.0.
    """
    return os.environ.get("TRUSTMODEL_EDGE_URL") or None


def supports_edge(sku: Sku) -> bool:
    """Whether this SKU has an edge code path in the SDK at all."""
    return sku is Sku.GOVERN


def build_client(*, use_edge: bool = False):
    """Construct a TrustModelClient for the requested transport.

    Imported lazily so this repo can be collected and inspected on a machine
    without the SDK installed.
    """
    try:
        import trustmodel
    except ImportError as exc:  # pragma: no cover - environment guard
        raise MissingCredential(
            "The `trustmodel` SDK is not importable. Install it:\n"
            "    pip install -e ../trustmodel-python-sdk\n"
            "or `pip install trustmodel`."
        ) from exc

    kwargs = {"api_key": api_key(), "base_url": base_url()}
    org = organization_id()
    if org:
        kwargs["organization_id"] = org
    if use_edge:
        url = edge_url()
        if not url:
            raise MissingCredential(
                "TRUSTMODEL_EDGE_URL is not set, so the edge arm cannot run.\n"
                "Resolve runbook test S3.0 first: ask which URL the demo's "
                "edge actually is."
            )
        kwargs["edge_url"] = url
    return trustmodel.TrustModelClient(**kwargs)


def sdk_version() -> str:
    try:
        import trustmodel

        return getattr(trustmodel, "__version__", "unknown")
    except ImportError:
        return "not-installed"
