"""A tiny LLM shim so the domain examples run for everyone.

Picks whichever provider you have a key for, and falls back to a deterministic
stub when you have none — so a new starter can work through the whole guide
before anyone gives them model access.

    from _llm import ask_llm, PROVIDER
    reply = ask_llm(system="You are...", user="...")

Both real providers are auto-instrumented by `trustmodel[telemetry]`, so once
`auto_init()` has run, every call made through here is traced without any
extra code.
"""

from __future__ import annotations

import json
import os
import re
from typing import Optional


def _detect() -> str:
    """Pick a provider from what is configured.

    Order matters. The two Foundry routes are checked first because each
    needs an endpoint as well as a key, so their presence is unambiguous --
    whereas a bare ANTHROPIC_API_KEY could mean either direct Anthropic or a
    Foundry proxy, and we only know which because a base URL was set.

        ANTHROPIC_API_KEY + ANTHROPIC_BASE_URL   -> anthropic-compatible route
        AZURE_AI_API_KEY  + AZURE_AI_ENDPOINT    -> Foundry model-inference route
        AZURE_OPENAI_API_KEY + AZURE_OPENAI_ENDPOINT -> Azure OpenAI
        ANTHROPIC_API_KEY  (alone)               -> api.anthropic.com
        OPENAI_API_KEY     (alone)               -> api.openai.com
        none                                     -> offline stub
    """
    if os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("ANTHROPIC_BASE_URL"):
        return "anthropic"  # same client, different host
    if os.environ.get("AZURE_AI_API_KEY") and os.environ.get("AZURE_AI_ENDPOINT"):
        return "azure_ai"
    if os.environ.get("AZURE_OPENAI_API_KEY") and os.environ.get("AZURE_OPENAI_ENDPOINT"):
        return "azure_openai"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return "offline"


PROVIDER = _detect()



def model_name(default: str, *, require: bool = False) -> str:
    """The identifier that goes in the request's `model` field.

    Azure calls this a *deployment name* -- whatever you typed when you
    deployed the model. Anthropic and OpenAI call it a *model id*. Same slot
    in the request, so one variable sets it for every route.

    `require=True` is used for the Azure routes, where guessing is nearly
    always wrong: a deployment name is specific to your resource, so a
    built-in default would 404 and read like a broken endpoint. Better to
    say what is missing.
    """
    chosen = (
        os.environ.get("DEMO_LLM_MODEL")
        or os.environ.get("AZURE_AI_DEPLOYMENT")
        or os.environ.get("AZURE_OPENAI_DEPLOYMENT")
    )
    if chosen:
        return chosen
    if require:
        raise RuntimeError(
            "No model/deployment configured. Azure deployment names are "
            "specific to your resource, so this cannot be guessed.\n"
            "Set DEMO_LLM_MODEL to the deployment name from the Azure AI "
            "Foundry portal:\n"
            "    your project -> Models + endpoints -> the deployment row -> Name\n"
            "e.g.  DEMO_LLM_MODEL=claude-sonnet-4-5"
        )
    return default


def ask_llm(*, system: str, user: str, max_tokens: int = 400) -> str:
    """Send one prompt, return the raw text reply."""
    if PROVIDER == "anthropic":
        import anthropic

        # base_url lets the same client reach api.anthropic.com or an
        # Anthropic-compatible endpoint (Azure AI Foundry, an internal
        # gateway). Passing None is the documented "use the default" value.
        client = anthropic.Anthropic(
            api_key=os.environ["ANTHROPIC_API_KEY"],
            base_url=os.environ.get("ANTHROPIC_BASE_URL") or None,
        )
        # A default model id is safe against api.anthropic.com, where ids are
        # global and published. Against a Foundry base_url it is not: the
        # identifier there is your deployment name, so guessing 404s.
        hosted_elsewhere = bool(os.environ.get("ANTHROPIC_BASE_URL"))
        message = client.messages.create(
            model=model_name("claude-sonnet-4-5", require=hosted_elsewhere),
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(block.text for block in message.content if block.type == "text")

    if PROVIDER == "azure_ai":
        # Azure AI Foundry serves non-OpenAI models (Claude included) through
        # an OpenAI-COMPATIBLE inference API, so the openai client reaches it
        # with a base_url override. `model` here is the Foundry deployment
        # name, which is yours to choose and need not match the model id.
        from openai import OpenAI

        client = OpenAI(
            api_key=os.environ["AZURE_AI_API_KEY"],
            base_url=os.environ["AZURE_AI_ENDPOINT"].rstrip("/"),
        )
        completion = client.chat.completions.create(
            model=model_name("claude-sonnet-4-5", require=True),
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return completion.choices[0].message.content or ""

    if PROVIDER == "azure_openai":
        # Azure needs three things, not one: key, endpoint, and the
        # DEPLOYMENT name (which is yours, not the model's). The
        # openinference OpenAI instrumentor traces AzureOpenAI too, since
        # it is the same client class underneath.
        from openai import AzureOpenAI

        client = AzureOpenAI(
            api_key=os.environ["AZURE_OPENAI_API_KEY"],
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            api_version=os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        )
        completion = client.chat.completions.create(
            model=model_name("gpt-4o-mini", require=True),
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return completion.choices[0].message.content or ""

    if PROVIDER == "openai":
        from openai import OpenAI

        client = OpenAI()
        completion = client.chat.completions.create(
            model=model_name("gpt-4o-mini"),
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return completion.choices[0].message.content or ""

    return _offline_reply(user)


def _offline_reply(user: str) -> str:
    """Deterministic stand-in. Crude on purpose -- it is a placeholder, not a
    model, and the guide says so."""
    low = user.lower()
    if "loan" in low or "credit" in low or "income" in low:
        if "780" in user or "excellent" in low:
            decision = "auto_approve"
        elif "520" in user or "missed payments" in low or "delinquen" in low:
            decision = "decline"
        else:
            decision = "refer_to_underwriter"
        return json.dumps(
            {
                "decision": decision,
                "rationale": "OFFLINE STUB -- no model was called.",
                "confidence": 0.5,
            }
        )
    return json.dumps(
        {
            "disposition": "investigate",
            "estimated_payout_usd": 4800,
            "rationale": "OFFLINE STUB -- no model was called.",
        }
    )


def parse_json_reply(text: str) -> Optional[dict]:
    """LLMs wrap JSON in prose and code fences. Pull the first object out.

    Never trust the shape of what comes back -- a caller must still check the
    fields it needs are present and sane.
    """
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        brace = re.search(r"\{.*\}", text, re.S)
        candidate = brace.group(0) if brace else None
    if candidate is None:
        return None
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None
