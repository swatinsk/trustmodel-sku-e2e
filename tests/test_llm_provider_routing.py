"""Provider selection must be predictable -- picking the wrong route sends a
key to the wrong host, which is a credential-handling mistake, not a bug."""

import importlib
import sys, os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "examples"))

_VARS = [
    "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL",
    "AZURE_AI_API_KEY", "AZURE_AI_ENDPOINT", "AZURE_AI_DEPLOYMENT",
    "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT",
    "OPENAI_API_KEY",
]


def _detect_with(monkeypatch, **env):
    for v in _VARS:
        monkeypatch.delenv(v, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import _llm
    return importlib.reload(_llm).PROVIDER


def test_nothing_configured_falls_back_offline(monkeypatch):
    assert _detect_with(monkeypatch) == "offline"


def test_anthropic_alone_goes_direct(monkeypatch):
    assert _detect_with(monkeypatch, ANTHROPIC_API_KEY="k") == "anthropic"


def test_anthropic_with_base_url_is_still_the_anthropic_client(monkeypatch):
    """A Foundry-hosted Claude is reached with the same client, different host."""
    assert _detect_with(
        monkeypatch, ANTHROPIC_API_KEY="k", ANTHROPIC_BASE_URL="https://x.invalid"
    ) == "anthropic"


def test_foundry_model_inference_route(monkeypatch):
    assert _detect_with(
        monkeypatch, AZURE_AI_API_KEY="k", AZURE_AI_ENDPOINT="https://x.invalid/models"
    ) == "azure_ai"


def test_azure_openai_route(monkeypatch):
    assert _detect_with(
        monkeypatch, AZURE_OPENAI_API_KEY="k", AZURE_OPENAI_ENDPOINT="https://x.invalid"
    ) == "azure_openai"


def test_a_key_without_its_endpoint_never_selects_that_route(monkeypatch):
    """Half-configured Azure must not win -- otherwise the client is built with
    no endpoint and fails at call time with a confusing error."""
    assert _detect_with(monkeypatch, AZURE_AI_API_KEY="k") == "offline"
    assert _detect_with(monkeypatch, AZURE_OPENAI_API_KEY="k") == "offline"


def test_explicit_routes_win_over_bare_keys(monkeypatch):
    """With both a Foundry endpoint and a bare OpenAI key present, the
    explicitly-endpointed route must win -- it is the unambiguous one."""
    assert _detect_with(
        monkeypatch,
        OPENAI_API_KEY="k",
        AZURE_AI_API_KEY="k2", AZURE_AI_ENDPOINT="https://x.invalid/models",
    ) == "azure_ai"


# -- guessing a deployment name is worse than refusing --------------------

def test_foundry_hosted_claude_refuses_to_guess_a_deployment(monkeypatch):
    """A deployment name is specific to the customer's Azure resource. A
    built-in default would 404 and read like a broken endpoint, so the
    Azure-hosted routes must say what is missing instead."""
    for v in _VARS + ["DEMO_LLM_MODEL"]:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://x.invalid/anthropic")
    import _llm
    _llm = importlib.reload(_llm)
    with pytest.raises(RuntimeError) as excinfo:
        _llm.ask_llm(system="x", user="y")
    assert "DEMO_LLM_MODEL" in str(excinfo.value)
    assert "Models + endpoints" in str(excinfo.value)


def test_direct_anthropic_may_default(monkeypatch):
    """No base_url means api.anthropic.com, where model ids are global."""
    for v in _VARS + ["DEMO_LLM_MODEL"]:
        monkeypatch.delenv(v, raising=False)
    import _llm
    _llm = importlib.reload(_llm)
    assert _llm.model_name("claude-sonnet-4-5") == "claude-sonnet-4-5"
