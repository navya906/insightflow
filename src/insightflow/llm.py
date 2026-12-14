"""The one LLM wrapper (cache layer 3). Both providers speak OpenAI chat-completions."""

import asyncio
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ValidationError

from insightflow.config import settings

ENDPOINTS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}
MAX_RETRIES = 2
BACKOFF_S = 0.5

_client: httpx.AsyncClient | None = None
_transport: httpx.AsyncBaseTransport | None = None


class LLMParseError(Exception):
    """Model output did not validate against the requested schema."""


class LLMResult(BaseModel):
    text: str
    parsed: BaseModel | None = None
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cache_hit: bool = False
    ms: int = 0


def set_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """Inject a transport (tests) and drop the current client."""
    global _client, _transport
    _transport = transport
    _client = None


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(transport=_transport, timeout=settings.llm_timeout_s)
    return _client


def _cache_path(key: str) -> Path:
    return Path(settings.llm_cache_dir) / key[:2] / f"{key}.json"


def _cache_key(
    model: str, messages: list[dict[str, str]], temperature: float, schema_json: Any
) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "schema": schema_json,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _write_cache(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


async def _post(provider: str, body: dict[str, Any]) -> dict[str, Any]:
    key = settings.gemini_api_key if provider == "gemini" else settings.openrouter_api_key
    headers = {"Authorization": f"Bearer {key}"}
    client = _get_client()
    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = await client.post(ENDPOINTS[provider], json=body, headers=headers)
        except httpx.TimeoutException:
            if attempt == MAX_RETRIES:
                raise
        else:
            if resp.status_code != 429 and resp.status_code < 500:
                resp.raise_for_status()
                data: dict[str, Any] = resp.json()
                return data
            if attempt == MAX_RETRIES:
                resp.raise_for_status()
        await asyncio.sleep(BACKOFF_S * (attempt + 1))
    raise RuntimeError("unreachable")


async def complete(
    tier: Literal["fast", "mid", "strong"],
    messages: list[dict[str, str]],
    *,
    schema: type[BaseModel] | None = None,
    temperature: float = 0.0,
) -> LLMResult:
    start = time.monotonic()
    spec = getattr(settings, f"model_{tier}")
    provider, _, model_id = spec.partition(":")
    if provider not in ENDPOINTS:
        raise ValueError(f"unknown LLM provider: {provider!r}")

    msgs = list(messages)
    schema_json = None
    if schema is not None:
        schema_json = schema.model_json_schema()
        msgs.append(
            {
                "role": "system",
                "content": "Respond only with JSON matching this JSON schema: "
                + json.dumps(schema_json),
            }
        )

    key = _cache_key(spec, msgs, temperature, schema_json)
    raw: dict[str, Any] | None = None
    cache_hit = False
    if settings.llm_cache_dir:
        path = _cache_path(key)
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            cache_hit = True

    if raw is None:
        body: dict[str, Any] = {"model": model_id, "messages": msgs, "temperature": temperature}
        if schema is not None:
            body["response_format"] = {"type": "json_object"}
        raw = await _post(provider, body)
        if settings.llm_cache_dir:
            _write_cache(_cache_path(key), raw)

    text = raw["choices"][0]["message"]["content"] or ""
    usage = raw.get("usage") or {}
    parsed: BaseModel | None = None
    if schema is not None:
        try:
            parsed = schema.model_validate_json(text)
        except ValidationError as e:
            raise LLMParseError(str(e)) from e

    return LLMResult(
        text=text,
        parsed=parsed,
        model=spec,
        tokens_in=usage.get("prompt_tokens", 0),
        tokens_out=usage.get("completion_tokens", 0),
        cache_hit=cache_hit,
        ms=int((time.monotonic() - start) * 1000),
    )
