from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

import httpx

from app.core.config import get_settings


class LLMProviderError(Exception):
    def __init__(self, message: str, *, code: str = "LLM_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: Dict[str, Any]
    extra_content: Optional[Dict[str, Any]] = None


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: List[ToolCallRequest] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    model: str = ""


class LLMProvider(Protocol):
    async def generate(
        self,
        *,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
    ) -> LLMResponse: ...


def compute_cost_usd(tokens_in: int, tokens_out: int) -> float:
    settings = get_settings()
    in_cost = (max(0, tokens_in) / 1_000_000.0) * settings.llm_input_cost_per_1m_usd
    out_cost = (max(0, tokens_out) / 1_000_000.0) * settings.llm_output_cost_per_1m_usd
    return round(in_cost + out_cost, 6)


class OpenAICompatibleLLMProvider:
    """Replaceable tool-calling provider compatible with Gemini, Groq, OpenRouter, and OpenAI."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.llm_api_key
        self.base_url = (base_url if base_url is not None else settings.resolved_llm_base_url).rstrip("/")
        self.model = model if model is not None else settings.llm_model
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else settings.llm_timeout_seconds

    async def generate(
        self,
        *,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
    ) -> LLMResponse:
        if not self.api_key or not self.api_key.strip():
            raise LLMProviderError(
                "LLM_API_KEY is not configured. Set LLM_API_KEY in backend/.env to enable Genie chat.",
                code="LLM_NOT_CONFIGURED",
            )

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        resp: Optional[httpx.Response] = None
        last_exc: Optional[Exception] = None
        retry_statuses = {429, 502, 503, 504}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(url, headers=headers, json=payload)
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    if attempt < 2:
                        await asyncio.sleep(1.0 * (attempt + 1))
                        continue
                    raise LLMProviderError("LLM provider request timed out.", code="LLM_TIMEOUT") from exc
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt < 2:
                        await asyncio.sleep(1.0 * (attempt + 1))
                        continue
                    raise LLMProviderError(f"LLM provider connection error: {exc}", code="LLM_UNAVAILABLE") from exc

                if resp.status_code in retry_statuses and attempt < 2:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                break

        if resp is None:
            raise LLMProviderError(f"LLM provider unavailable: {last_exc}", code="LLM_UNAVAILABLE")

        if resp.status_code == 429:
            raise LLMProviderError("LLM provider rate limit exceeded. Please retry shortly.", code="LLM_RATE_LIMITED")
        if resp.status_code >= 400:
            raise LLMProviderError(
                f"LLM provider returned HTTP {resp.status_code}.",
                code="LLM_HTTP_ERROR",
            )

        try:
            data = resp.json()
            choice = data["choices"][0]
            msg = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError("LLM provider returned a malformed response.", code="LLM_MALFORMED") from exc

        raw_content = msg.get("content")
        content = raw_content if isinstance(raw_content, str) else ""

        parsed_calls: List[ToolCallRequest] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            name = fn.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            raw_args = fn.get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                if not isinstance(args, dict):
                    args = {}
            except (ValueError, TypeError):
                args = {}
            parsed_calls.append(
                ToolCallRequest(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=name.strip(),
                    arguments=args,
                    extra_content=tc.get("extra_content") if isinstance(tc.get("extra_content"), dict) else None,
                )
            )

        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)

        return LLMResponse(
            content=content,
            tool_calls=parsed_calls,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=compute_cost_usd(tokens_in, tokens_out),
            model=str(data.get("model") or self.model),
        )
