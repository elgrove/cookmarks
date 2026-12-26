from typing import Any

import httpx
import pytest

from app.services.ai.openrouter import OpenRouterProvider
from app.services.recipe_enrichment.schema import ENRICHMENT_JSON_SCHEMA


def test_complete_sends_strict_json_schema(monkeypatch: Any) -> None:
    """Structured requests must not be routed to a provider without schema support."""
    captured: dict[str, Any] = {}

    def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        captured.update(kwargs["json"])
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {},
            },
        )

    monkeypatch.setattr("app.services.ai.openrouter.httpx.post", fake_post)
    provider = OpenRouterProvider(api_key="test-key")

    content, usage = provider._complete(
        "Return JSON.", "openai/gpt-oss-120b", schema={"type": "object"}
    )

    assert content == "{}"
    assert usage.finish_reason == "stop"
    assert captured["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "cookmarks_response",
            "strict": True,
            "schema": {"type": "object", "additionalProperties": False},
        },
    }
    assert captured["provider"] == {"require_parameters": True}
    assert captured["max_tokens"] == 4_096


def test_complete_uses_larger_bound_for_gemma_enrichment(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}

    def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        captured.update(kwargs["json"])
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {},
            },
        )

    monkeypatch.setattr("app.services.ai.openrouter.httpx.post", fake_post)
    provider = OpenRouterProvider(api_key="test-key")

    provider._complete(
        "Return JSON.", "google/gemma-4-31b-it", schema=ENRICHMENT_JSON_SCHEMA
    )

    assert captured["max_tokens"] == 8_192


def test_complete_honours_explicit_structured_output_bound(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}

    def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        captured.update(kwargs["json"])
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "[]"}}],
                "usage": {},
            },
        )

    monkeypatch.setattr("app.services.ai.openrouter.httpx.post", fake_post)
    provider = OpenRouterProvider(api_key="test-key")

    provider._complete(
        "Classify.",
        "google/gemini-2.5-flash-lite",
        schema={"type": "array"},
        max_output_tokens=1_024,
    )

    assert captured["max_tokens"] == 1_024


def test_complete_retries_without_temperature_when_the_model_rejects_it(monkeypatch: Any) -> None:
    sent: list[dict[str, Any]] = []

    def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        sent.append(dict(kwargs["json"]))
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
        if "temperature" in kwargs["json"]:
            message = "No endpoints found that can handle the requested parameters."
            return httpx.Response(
                404, request=request, json={"error": {"message": message, "code": 404}}
            )
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]},
        )

    monkeypatch.setattr("app.services.ai.openrouter.httpx.post", fake_post)

    text, _ = OpenRouterProvider(api_key="key")._complete("prompt", "model", schema={"type": "object"})

    assert text == "{}"
    assert ["temperature" in payload for payload in sent] == [True, False]


def test_complete_reports_unsupported_parameters_other_than_temperature(monkeypatch: Any) -> None:
    calls = 0

    def fake_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal calls
        calls += 1
        message = "No endpoints found that can handle the requested parameters."
        return httpx.Response(
            404,
            request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
            json={"error": {"message": message, "code": 404}},
        )

    monkeypatch.setattr("app.services.ai.openrouter.httpx.post", fake_post)

    with pytest.raises(ValueError, match="requested parameters"):
        OpenRouterProvider(api_key="key")._complete("prompt", "model", schema={"type": "object"})
    assert calls == 2
