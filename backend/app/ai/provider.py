"""LLM provider abstraction.

The product must work with no provider at all, so this layer is optional by
construction: `get_provider()` returns None unless a key is actually
configured, and every caller has a real non-AI path.
"""

from __future__ import annotations

from typing import Protocol

import httpx

from app.config import settings
from app.logging_conf import get_logger

log = get_logger(__name__)


class LLMError(RuntimeError):
    """Raised when a provider call fails. Callers must degrade gracefully."""


class LLMProvider(Protocol):
    name: str

    async def complete(self, system: str, user: str) -> str: ...


class OpenAICompatProvider:
    """Any OpenAI-compatible chat-completions endpoint.

    Works with OpenAI, OpenRouter, Groq, Together, Inception Labs and local
    llama.cpp servers. Some diffusion models (e.g. Inception Mercury) reserve
    part of the token budget for internal reasoning, so the limit is generous.
    """

    name = "openai_compatible"

    def __init__(self, api_key: str, base_url: str, model: str, temperature: float, timeout: float) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._temperature = temperature
        self._timeout = timeout

    async def complete(self, system: str, user: str) -> str:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self._temperature,
            "max_tokens": 1500,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(
                        f"{self._base_url}/chat/completions", json=payload, headers=headers
                    )
                if resp.status_code >= 400:
                    raise LLMError(f"provider returned HTTP {resp.status_code}: {resp.text[:200]}")
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise LLMError("provider returned no choices")
                content = (choices[0].get("message") or {}).get("content")
                return (content or "").strip()
            except (httpx.HTTPError, LLMError, ValueError, KeyError) as exc:
                last_error = exc
                if attempt == 0:
                    log.info("LLM call failed (%s); retrying once", exc)
                    continue
        raise LLMError(str(last_error) if last_error else "unknown provider error")


def get_provider() -> LLMProvider | None:
    """Return a provider only if one is genuinely usable."""
    if not settings.llm_enabled:
        return None
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatProvider(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            timeout=settings.llm_timeout_seconds,
        )
    return None


def provider_status() -> dict[str, object]:
    """Truthful status for the settings screen. Never exposes the key."""
    return {
        "llm_configured": settings.llm_enabled,
        "provider": settings.llm_provider if settings.llm_enabled else "none",
        "model": settings.llm_model if settings.llm_enabled else "",
        "deterministic_always_available": True,
    }
