"""The language models, behind one door.

Each provider is a different URL and a slightly different JSON shape, and
nothing else. Wrapping them means the rest of the tool never knows or cares
which one is answering, and adding another is a dozen lines here rather than
a change everywhere.

Worth being clear about the division of labour. **The model never produces a
number.** Probabilities come from the archive; the model is given them and
asked to explain what they mean. Language models are fluent about likelihood
and bad at estimating it, and a plausible-sounding percentage with nothing
behind it is worse than no percentage at all.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

PROVIDERS: Dict[str, Dict[str, Any]] = {
    "claude": {
        "label": "Claude (Anthropic)",
        "url": "https://api.anthropic.com/v1/messages",
        "models": ["claude-sonnet-4-6", "claude-opus-4-1", "claude-haiku-4-5"],
        "max_tokens": 4000,
        "key_name": "anthropic_key",
        "key_hint": "sk-ant-...",
        "get_key": "https://console.anthropic.com",
    },
    "openai": {
        "label": "ChatGPT (OpenAI)",
        "url": "https://api.openai.com/v1/chat/completions",
        "models": ["gpt-4o", "gpt-4o-mini", "o4-mini"],
        "max_tokens": 4000,
        "key_name": "openai_key",
        "key_hint": "sk-...",
        "get_key": "https://platform.openai.com/api-keys",
    },
    "minimax": {
        "label": "MiniMax",
        # api.minimax.io, not api.minimax.chat, the second is a different
        # service and answers with an invalid-key error whatever you send it,
        # which is a confusing way to find out you had the wrong host.
        "url": "https://api.minimax.io/v1/text/chatcompletion_v2",
        # Text-01 first: this job is four sentences about a table that has
        # already been computed, and a reasoning model spends its budget
        # thinking before it writes.
        "models": ["MiniMax-Text-01", "MiniMax-M2.7-highspeed"],
        # MiniMax bills per request on a plan rather than per token, so there
        # is nothing to save by capping this and plenty to lose, a reasoning
        # model that runs out mid-thought returns nothing at all.
        #
        # The others bill per token, so they keep a sane default. A blanket
        # 32,000 there would be paying for headroom nobody uses.
        "max_tokens": 32000,
        "key_name": "minimax_key",
        "key_hint": "eyJ...",
        "get_key": "https://platform.minimax.io",
    },
    "gemini": {
        "label": "Gemini (Google)",
        "url": "https://generativelanguage.googleapis.com/v1beta/models",
        "models": ["gemini-2.0-flash", "gemini-2.5-pro", "gemini-2.0-flash-lite"],
        "max_tokens": 4000,
        "key_name": "gemini_key",
        "key_hint": "AIza...",
        "get_key": "https://aistudio.google.com/apikey",
    },
    "none": {
        "label": "No model - numbers only",
        "url": "",
        "models": [],
        "key_name": "",
        "key_hint": "",
        "get_key": "",
    },
}


def default_tokens(provider: str) -> int:
    """How much room to give the answer, per provider."""
    return int(PROVIDERS.get(provider, {}).get("max_tokens") or 4000)


def default_model(provider: str) -> str:
    """The first listed, which is the one to reach for if unsure."""
    models = PROVIDERS.get(provider, {}).get("models") or []
    return models[0] if models else ""


class ProviderError(RuntimeError):
    pass


def _post(url: str, headers: Dict[str, str], body: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:400]
        raise ProviderError(f"{err.code} from the model: {detail}") from err
    except (OSError, http.client.HTTPException) as err:  # no connection, or one that stopped part way
        raise ProviderError(f"Could not reach the model: {getattr(err, 'reason', err)}") from err


def ask(provider: str, key: str, system: str, prompt: str,
        model: Optional[str] = None, max_tokens: Optional[int] = None) -> str:
    """One question, one answer, whichever provider is configured.

    The budget is deliberately generous. Reasoning models, MiniMax M2, o-series,
    the thinking variants, spend it internally before writing anything, so a
    tight limit gets you finish_reason "length" and an empty string rather than
    a short answer. Four thousand costs nothing on a few sentences and stops
    that happening.
    """
    if provider == "none":
        return ""

    spec = PROVIDERS.get(provider)
    if not spec:
        raise ProviderError(f"Unknown provider: {provider}")

    use = model or default_model(provider)
    max_tokens = max_tokens or default_tokens(provider)

    if provider == "claude":
        out = _post(spec["url"],
                    {"x-api-key": key, "anthropic-version": "2023-06-01"},
                    {"model": use, "max_tokens": max_tokens, "system": system,
                     "messages": [{"role": "user", "content": prompt}]})
        parts = [b.get("text", "") for b in out.get("content", [])
                 if b.get("type") == "text"]
        return "\n".join(p for p in parts if p).strip()

    if provider in ("openai", "minimax"):
        out = _post(spec["url"], {"Authorization": f"Bearer {key}"},
                    {"model": use, "max_tokens": max_tokens,
                     "messages": [{"role": "system", "content": system},
                                  {"role": "user", "content": prompt}]})
        choices = out.get("choices") or []

        if not choices:
            # MiniMax reports refusals in base_resp rather than as an HTTP
            # error, so the useful part is in the body.
            base = out.get("base_resp") or {}
            if base.get("status_msg"):
                raise ProviderError(f"{base.get('status_msg')} "
                                    f"(code {base.get('status_code')})")
            raise ProviderError(f"The model returned nothing usable: {str(out)[:200]}")

        msg = choices[0].get("message", {}) or {}
        text = (msg.get("content") or "").strip()

        # Reasoning models return their working separately. If content is empty
        # but there is reasoning, the answer is usually at the end of it,
        # better to show that than to report nothing.
        if not text:
            thinking = (msg.get("reasoning_content") or msg.get("reasoning") or "").strip()
            if thinking:
                text = thinking

        if not text:
            reason = choices[0].get("finish_reason") or "no reason given"

            if reason == "length":
                raise ProviderError(
                    "The model used its whole budget thinking and wrote nothing. "
                    "That is a reasoning model behaving normally on too small a "
                    "limit, try a non-reasoning model from the menu.")

            raise ProviderError(f"The model returned an empty answer ({reason}).")

        return text

    if provider == "gemini":
        url = f"{spec['url']}/{use}:generateContent?key={key}"
        out = _post(url, {},
                    {"system_instruction": {"parts": [{"text": system}]},
                     "contents": [{"parts": [{"text": prompt}]}],
                     "generationConfig": {"maxOutputTokens": max_tokens}})
        cands = out.get("candidates") or []
        if not cands:
            raise ProviderError(f"The model returned nothing usable: {str(out)[:200]}")
        parts = cands[0].get("content", {}).get("parts", [])
        return "\n".join(p.get("text", "") for p in parts).strip()

    raise ProviderError(f"No handler for {provider}")


def menu() -> List[tuple]:
    """The providers, in the order they are offered."""
    return [(k, v["label"]) for k, v in PROVIDERS.items()]
