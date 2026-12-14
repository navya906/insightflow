from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from insightflow import llm
from insightflow.config import settings


class Answer(BaseModel):
    value: int


def _ok(content: str) -> dict[str, object]:
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 3},
    }


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[httpx.Request]]:
    monkeypatch.setattr(settings, "llm_cache_dir", "")
    monkeypatch.setattr(llm, "BACKOFF_S", 0)
    yield []
    llm.set_transport(None)


def _install(calls: list[httpx.Request], handler: Callable[[int], httpx.Response]) -> None:
    def h(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return handler(len(calls))

    llm.set_transport(httpx.MockTransport(h))


MSGS = [{"role": "user", "content": "hi"}]


async def test_plain(calls: list[httpx.Request]) -> None:
    _install(calls, lambda n: httpx.Response(200, json=_ok("hello")))
    r = await llm.complete("fast", MSGS)
    assert r.text == "hello"
    assert (r.tokens_in, r.tokens_out, r.cache_hit, r.parsed) == (5, 3, False, None)
    assert calls[0].url.host == "generativelanguage.googleapis.com"


async def test_schema_parses(calls: list[httpx.Request]) -> None:
    _install(calls, lambda n: httpx.Response(200, json=_ok('{"value": 4}')))
    r = await llm.complete("strong", MSGS, schema=Answer)
    assert r.parsed == Answer(value=4)
    assert calls[0].url.host == "openrouter.ai"
    assert b"json_object" in calls[0].content


async def test_bad_json_raises(calls: list[httpx.Request]) -> None:
    _install(calls, lambda n: httpx.Response(200, json=_ok("not json")))
    with pytest.raises(llm.LLMParseError):
        await llm.complete("mid", MSGS, schema=Answer)
    assert len(calls) == 1


async def test_retry_on_429(calls: list[httpx.Request]) -> None:
    _install(calls, lambda n: httpx.Response(429) if n == 1 else httpx.Response(200, json=_ok("x")))
    r = await llm.complete("fast", MSGS)
    assert r.text == "x"
    assert len(calls) == 2


async def test_cache(
    calls: list[httpx.Request], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "llm_cache_dir", str(tmp_path))
    _install(calls, lambda n: httpx.Response(200, json=_ok("cached")))
    first = await llm.complete("fast", MSGS)
    second = await llm.complete("fast", MSGS)
    assert (first.cache_hit, second.cache_hit) == (False, True)
    assert second.text == "cached"
    assert len(calls) == 1
    other = await llm.complete("fast", MSGS, temperature=0.5)
    assert other.cache_hit is False
    assert len(calls) == 2
