"""Loopback-only OpenAI-compatible LLM gateway with mandatory PII egress scrubbing."""

from __future__ import annotations

import contextlib
import json
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from .routing import DEFAULT_LLM_BASE_URL, ModelRouter
from .scrubber import scrub

TModel = TypeVar("TModel", bound=BaseModel)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_INVENTORY_TTL_S = 30.0

_CLOSED_THOUGHT_RE = re.compile(
    r"<think>.*?</think>|<thought>.*?</thought>|<\|thought\|>.*?<\|/thought\|>",
    re.DOTALL | re.IGNORECASE,
)
_UNCLOSED_THOUGHT_RE = re.compile(
    r"(?:<think>|<thought>|<\|thought\|>).*$",
    re.DOTALL | re.IGNORECASE,
)


def strip_reasoning_tags(text: str) -> str:
    """Remove closed and truncated reasoning tags (`<think>`, `<thought>`, `<|thought|>`)."""
    cleaned = _CLOSED_THOUGHT_RE.sub("", text or "")
    cleaned = _UNCLOSED_THOUGHT_RE.sub("", cleaned)
    return cleaned.strip()


class GatewayError(RuntimeError):
    """Raised when the local inference server is unreachable, misconfigured, or invalid."""


def ensure_loopback_url(url: str) -> str:
    """Enforce that local LLM inference stays strictly on loopback (zero outbound data)."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.username or parsed.password:
        raise GatewayError(
            "refusing LLM URL with embedded credentials; pass secrets via VITALIS_LMS_API_KEY"
        )
    if parsed.scheme not in {"http", "https"} or host not in LOOPBACK_HOSTS:
        raise GatewayError(
            f"refusing non-loopback LLM URL {url!r}: Vitalis permits loopback inference only"
        )
    return url.rstrip("/")


@dataclass(slots=True)
class CompletionResult:
    text: str
    model_id: str
    usage: dict[str, int] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class StructuredResult:
    obj: Any
    completion: CompletionResult
    repaired: bool = False


class LLMGateway:
    """Async client for local OpenAI-compatible servers (LiteRT-LM / LM Studio / Ollama / llama.cpp)."""

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_LLM_BASE_URL,
        api_key: str | None = None,
        router: ModelRouter | None = None,
        timeout_s: float = 120.0,
        audit_callback: Callable[[dict[str, Any]], None] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = ensure_loopback_url(base_url)
        self.router = router or ModelRouter(base_url=self.base_url)
        self._audit_callback = audit_callback
        self._inventory_cache: tuple[float, list[str]] | None = None
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(timeout_s),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def invalidate_inventory_cache(self) -> None:
        self._inventory_cache = None

    async def inventory(self, *, force_refresh: bool = False) -> list[str]:
        now = time.monotonic()
        if (
            not force_refresh
            and self._inventory_cache is not None
            and (now - self._inventory_cache[0]) < _INVENTORY_TTL_S
        ):
            return list(self._inventory_cache[1])
        try:
            res = await self._client.get("/models")
            res.raise_for_status()
            payload = res.json()
            models = [
                str(item["id"])
                for item in (payload.get("data") or [])
                if isinstance(item, dict) and item.get("id")
            ]
            self._inventory_cache = (now, models)
            return list(models)
        except Exception as exc:
            self._inventory_cache = None
            raise GatewayError(f"failed to query local models at {self.base_url}: {exc}") from exc

    def _scrub_value(self, val: Any) -> Any:
        if isinstance(val, str):
            return scrub(val).text
        if isinstance(val, list):
            return [self._scrub_value(item) for item in val]
        if isinstance(val, dict):
            return {k: self._scrub_value(v) for k, v in val.items()}
        return val

    def _scrub_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for msg in messages:
            cleaned: dict[str, Any] = {"role": msg["role"]}
            content = msg.get("content")
            if isinstance(content, list):
                parts: list[dict[str, Any]] = []
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    ptype = part.get("type")
                    if ptype == "text":
                        parts.append({**part, "text": scrub(str(part.get("text") or "")).text})
                    elif ptype == "image_url":
                        # Preserve image_url data URI untouched; never regex-scan base64 pixels.
                        parts.append(dict(part))
                    else:
                        parts.append(self._scrub_value(part))
                cleaned["content"] = parts
            elif content is not None:
                cleaned["content"] = scrub(str(content)).text
            else:
                cleaned["content"] = ""

            if "name" in msg and msg["name"] is not None:
                cleaned["name"] = str(msg["name"])
            if "tool_call_id" in msg and msg["tool_call_id"] is not None:
                cleaned["tool_call_id"] = str(msg["tool_call_id"])
            if "tool_calls" in msg and isinstance(msg["tool_calls"], list):
                scrubbed_calls: list[dict[str, Any]] = []
                for tc in msg["tool_calls"]:
                    if not isinstance(tc, dict):
                        continue
                    tc_copy = dict(tc)
                    fn = tc_copy.get("function")
                    if isinstance(fn, dict):
                        fn_copy = dict(fn)
                        if isinstance(fn_copy.get("arguments"), str):
                            fn_copy["arguments"] = scrub(fn_copy["arguments"]).text
                        elif isinstance(fn_copy.get("arguments"), dict):
                            fn_copy["arguments"] = self._scrub_value(fn_copy["arguments"])
                        tc_copy["function"] = fn_copy
                    scrubbed_calls.append(tc_copy)
                cleaned["tool_calls"] = scrubbed_calls
            out.append(cleaned)
        return out

    async def _resolve_model(self, role: str) -> tuple[str, float, int, float | None, int | None]:
        cfg = self.router.get(role)
        try:
            avail = await self.inventory()
            resolved = self.router.resolve(avail).get(role)
            model_id = resolved or cfg.model
        except GatewayError:
            model_id = cfg.model
        return model_id, cfg.temperature, cfg.max_tokens, cfg.top_p, cfg.top_k

    def _record_audit(self, role: str, model_id: str, usage: dict[str, int]) -> None:
        if self._audit_callback is not None:
            with contextlib.suppress(Exception):
                self._audit_callback({"role": role, "model_id": model_id, "usage": usage})

    async def complete(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        (
            model_id,
            default_temp,
            default_max,
            default_top_p,
            default_top_k,
        ) = await self._resolve_model(role)
        scrubbed = self._scrub_messages(messages)
        body: dict[str, Any] = {
            "model": model_id,
            "messages": scrubbed,
            "temperature": default_temp if temperature is None else temperature,
            "max_tokens": default_max if max_tokens is None else max_tokens,
            "stream": False,
        }
        if default_top_p is not None:
            body["top_p"] = default_top_p
        if default_top_k is not None and default_top_k > 0:
            body["top_k"] = default_top_k
        if response_format is not None:
            body["response_format"] = response_format
        try:
            res = await self._client.post("/chat/completions", json=body)
            res.raise_for_status()
            data = res.json()
        except Exception as exc:
            self._inventory_cache = None
            raise GatewayError(f"local LLM completion failed: {exc}") from exc

        choices = data.get("choices") or []
        if not choices:
            raise GatewayError("local LLM returned empty choices")
        msg = choices[0].get("message") or {}
        content = strip_reasoning_tags(str(msg.get("content") or ""))
        usage = {
            k: int(v) for k, v in (data.get("usage") or {}).items() if isinstance(v, (int, float))
        }
        self._record_audit(role, model_id, usage)
        return CompletionResult(text=content, model_id=model_id, usage=usage)

    async def complete_with_tools(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> CompletionResult:
        """Execute one chat completion with OpenAI `tools`; raises GatewayError on runtime reject."""
        cfg = self.router.get(role)
        if not cfg.supports_native_tools:
            raise GatewayError(f"role {role!r} has supports_native_tools=False")
        (
            model_id,
            default_temp,
            default_max,
            default_top_p,
            default_top_k,
        ) = await self._resolve_model(role)
        scrubbed = self._scrub_messages(messages)
        body: dict[str, Any] = {
            "model": model_id,
            "messages": scrubbed,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": default_temp if temperature is None else temperature,
            "max_tokens": default_max if max_tokens is None else max_tokens,
            "stream": False,
        }
        if default_top_p is not None:
            body["top_p"] = default_top_p
        if default_top_k is not None and default_top_k > 0:
            body["top_k"] = default_top_k
        try:
            res = await self._client.post("/chat/completions", json=body)
            res.raise_for_status()
            data = res.json()
        except Exception as exc:
            self._inventory_cache = None
            raise GatewayError(f"local LLM tool completion failed: {exc}") from exc

        choices = data.get("choices") or []
        if not choices:
            raise GatewayError("local LLM returned empty choices")
        msg = choices[0].get("message") or {}
        content = strip_reasoning_tags(str(msg.get("content") or ""))
        raw_calls = msg.get("tool_calls") or []
        tool_calls = [
            tc for tc in raw_calls if isinstance(tc, dict) and isinstance(tc.get("function"), dict)
        ]
        usage = {
            k: int(v) for k, v in (data.get("usage") or {}).items() if isinstance(v, (int, float))
        }
        self._record_audit(role, model_id, usage)
        return CompletionResult(text=content, model_id=model_id, usage=usage, tool_calls=tool_calls)

    async def complete_structured(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        schema_model: type[TModel],
        temperature: float | None = None,
    ) -> StructuredResult:
        schema = schema_model.model_json_schema()
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": schema_model.__name__,
                "strict": True,
                "schema": schema,
            },
        }
        comp = await self.complete(
            role=role,
            messages=messages,
            response_format=response_format,
            temperature=temperature,
        )
        parsed = _extract_json_obj(comp.text)
        repaired = False
        if parsed is not None:
            try:
                return StructuredResult(
                    obj=schema_model.model_validate(parsed), completion=comp, repaired=False
                )
            except ValidationError:
                pass

        # Single structured JSON repair pass
        repaired = True
        repair_messages: list[dict[str, Any]] = [
            *messages,
            {"role": "assistant", "content": comp.text},
            {
                "role": "user",
                "content": (
                    "Your output did not validate against the required JSON schema. "
                    f"Return ONLY valid JSON matching schema {schema_model.__name__}."
                ),
            },
        ]
        comp2 = await self.complete(
            role=role,
            messages=repair_messages,
            response_format=response_format,
            temperature=temperature,
        )
        parsed2 = _extract_json_obj(comp2.text)
        if parsed2 is None:
            raise GatewayError("local LLM did not return valid JSON")
        try:
            obj = schema_model.model_validate(parsed2)
        except ValidationError as exc:
            raise GatewayError(f"structured validation failed after repair: {exc}") from exc
        return StructuredResult(obj=obj, completion=comp2, repaired=repaired)

    async def stream_chat(self, *, role: str, messages: list[dict[str, Any]]) -> AsyncIterator[str]:
        (
            model_id,
            default_temp,
            default_max,
            default_top_p,
            default_top_k,
        ) = await self._resolve_model(role)
        scrubbed = self._scrub_messages(messages)
        body: dict[str, Any] = {
            "model": model_id,
            "messages": scrubbed,
            "temperature": default_temp,
            "max_tokens": default_max,
            "stream": True,
        }
        if default_top_p is not None:
            body["top_p"] = default_top_p
        if default_top_k is not None and default_top_k > 0:
            body["top_k"] = default_top_k
        async with self._client.stream("POST", "/chat/completions", json=body) as res:
            res.raise_for_status()
            async for line in res.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                payload_str = line[5:].strip()
                if not payload_str:
                    continue
                if payload_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload_str)
                except json.JSONDecodeError:
                    continue
                delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content")
                if delta:
                    yield str(delta)


def _extract_json_obj(text: str) -> dict[str, Any] | None:
    cleaned = strip_reasoning_tags(text)
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(cleaned[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


__all__ = [
    "LOOPBACK_HOSTS",
    "CompletionResult",
    "GatewayError",
    "LLMGateway",
    "StructuredResult",
    "ensure_loopback_url",
    "strip_reasoning_tags",
]
