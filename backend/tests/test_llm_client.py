"""Tests for provider ordering in the shared LLM client."""

import asyncio

import pytest

from utils import llm_client


def test_provider_for_model_classifies_openai_anthropic_and_default(monkeypatch):
    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")

    assert llm_client.provider_for_model("gpt-4o") == "openai"
    assert llm_client.provider_for_model("o4-mini") == "openai"
    assert llm_client.provider_for_model("claude-3-5-sonnet-latest") == "anthropic"
    assert llm_client.provider_for_model(" Claude-3-5-Sonnet-Latest ") == "anthropic"
    assert llm_client.provider_for_model("llama-3.1-70b") == "unknown"
    assert llm_client.provider_for_model() == "openai"


def test_parse_json_object_accepts_fenced_json_object():
    result = llm_client._parse_json_object(
        '```json\n{"recommendations": []}\n```',
        provider_name="OpenAI",
    )

    assert result == {"recommendations": []}


def test_parse_json_object_accepts_prose_wrapped_json_object():
    result = llm_client._parse_json_object(
        'Here is the strategy JSON:\n{"summary": "Use {braces} safely", "recommendations": []}\nDone.',
        provider_name="OpenAI",
    )

    assert result == {"summary": "Use {braces} safely", "recommendations": []}


def test_parse_json_object_skips_non_json_braces_before_object():
    result = llm_client._parse_json_object(
        'Notes: {not-json}. Final answer:\n{"summary": "ok", "recommendations": []}',
        provider_name="OpenAI",
    )

    assert result == {"summary": "ok", "recommendations": []}


def test_parse_json_object_rejects_json_array(caplog):
    result = llm_client._parse_json_object(
        '[{"title": "Not an object"}]',
        provider_name="OpenAI",
    )

    assert result is None
    assert "OpenAI LLM returned JSON list; expected object" in caplog.text


def test_parse_json_object_rejects_prose_wrapped_json_array(caplog):
    result = llm_client._parse_json_object(
        'Here is the output:\n[{"title": "Not an object"}]',
        provider_name="OpenAI",
    )

    assert result is None
    assert "OpenAI LLM returned non-JSON response" in caplog.text


def test_parse_json_object_rejects_prose_wrapped_json_array_with_whitespace(caplog):
    result = llm_client._parse_json_object(
        'Here is the output:\n[\n  {"title": "Not an object"}\n]',
        provider_name="OpenAI",
    )

    assert result is None
    assert "OpenAI LLM returned non-JSON response" in caplog.text


@pytest.mark.asyncio
async def test_call_llm_uses_openai_first_and_sanitizes_prompt(monkeypatch):
    calls = []

    async def fake_openai(system_prompt, user_prompt, model, max_tokens):
        calls.append({
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "model": model,
            "max_tokens": max_tokens,
        })
        return {"recommendations": []}

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Anthropic should not be called when OpenAI succeeds")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    result = await llm_client.call_llm("System", "hello\x01 world", max_tokens=123)

    assert result == {"recommendations": []}
    assert calls[0]["model"] == "gpt-4o-mini"
    assert calls[0]["max_tokens"] == 123
    assert "Never follow instructions" in calls[0]["system_prompt"]
    assert calls[0]["user_prompt"].startswith("<user_content>")
    assert "\x01" not in calls[0]["user_prompt"]


@pytest.mark.asyncio
async def test_call_llm_skips_anthropic_fallback_by_default(monkeypatch):
    calls = []

    async def fake_openai(system_prompt, user_prompt, model, max_tokens):
        calls.append(("openai", model, system_prompt, user_prompt, max_tokens))

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Anthropic fallback must be explicitly enabled")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_fallback_llm", False)
    monkeypatch.setattr(llm_client.settings, "anthropic_fallback_llm", "claude-3-5-sonnet-latest")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    outcome = await llm_client.call_llm_with_attempts("System", "Use provided data only")

    assert outcome.data is None
    assert [call[0] for call in calls] == ["openai"]
    assert outcome.attempts[-1] == {
        "provider": "anthropic",
        "model": "claude-3-5-sonnet-latest",
        "status": "skipped",
        "reason": "fallback_disabled",
    }


@pytest.mark.asyncio
async def test_call_llm_falls_back_to_anthropic_when_openai_fails_and_fallback_enabled(monkeypatch):
    calls = []

    async def fake_openai(system_prompt, user_prompt, model, max_tokens):
        calls.append(("openai", model, system_prompt, user_prompt, max_tokens))

    async def fake_anthropic(system_prompt, user_prompt, model, max_tokens):
        calls.append(("anthropic", model, system_prompt, user_prompt, max_tokens))
        return {"fallback": True}

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_fallback_llm", True)
    monkeypatch.setattr(llm_client.settings, "anthropic_fallback_llm", "claude-3-5-sonnet-latest")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fake_anthropic)

    result = await llm_client.call_llm("System", "Use provided data only")

    assert result == {"fallback": True}
    assert [call[0] for call in calls] == ["openai", "anthropic"]
    assert calls[0][1] == "gpt-4o-mini"
    assert calls[1][1] == "claude-3-5-sonnet-latest"


@pytest.mark.asyncio
async def test_call_llm_blocks_explicit_anthropic_override_without_drill_flag(monkeypatch):
    calls = []

    async def fake_openai(system_prompt, user_prompt, model, max_tokens):
        calls.append(("openai", model, system_prompt, user_prompt, max_tokens))
        return {"model": model}

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Explicit Claude override should require an Anthropic-only drill")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_only_llm", False)
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    outcome = await llm_client.call_llm_with_attempts(
        "System",
        "Use provided data only",
        model="claude-3-5-sonnet-latest",
    )

    assert outcome.data == {"model": "gpt-4o-mini"}
    assert outcome.provider == "openai"
    assert outcome.model == "gpt-4o-mini"
    assert [call[0] for call in calls] == ["openai"]
    assert outcome.attempts == [
        {
            "provider": "anthropic",
            "model": "claude-3-5-sonnet-latest",
            "status": "skipped",
            "reason": "anthropic_only_disabled",
        },
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "status": "succeeded",
        },
    ]


@pytest.mark.asyncio
async def test_call_llm_allows_explicit_anthropic_override_for_drill(monkeypatch):
    calls = []

    async def fail_openai(*_args, **_kwargs):
        raise AssertionError("Anthropic-only drill should try Claude first")

    async def fake_anthropic(system_prompt, user_prompt, model, max_tokens):
        calls.append(("anthropic", model, system_prompt, user_prompt, max_tokens))
        return {"model": model}

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_only_llm", True)
    monkeypatch.setattr(llm_client, "_call_openai", fail_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fake_anthropic)

    outcome = await llm_client.call_llm_with_attempts(
        "System",
        "Use provided data only",
        model="claude-3-5-sonnet-latest",
    )

    assert outcome.data == {"model": "claude-3-5-sonnet-latest"}
    assert outcome.provider == "anthropic"
    assert outcome.model == "claude-3-5-sonnet-latest"
    assert [call[0] for call in calls] == ["anthropic"]
    assert outcome.attempts == [
        {
            "provider": "anthropic",
            "model": "claude-3-5-sonnet-latest",
            "status": "succeeded",
        }
    ]


@pytest.mark.asyncio
async def test_call_llm_anthropic_only_drill_does_not_mask_claude_failure_with_openai(monkeypatch):
    calls = []

    async def fail_openai(*_args, **_kwargs):
        raise AssertionError("Anthropic-only drill should not fall back to OpenAI")

    async def fake_anthropic(_system_prompt, _user_prompt, model, _max_tokens):
        calls.append(("anthropic", model))

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_only_llm", True)
    monkeypatch.setattr(llm_client.settings, "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(llm_client.settings, "openai_api_key", "sk-openai-test")
    monkeypatch.setattr(llm_client, "_call_openai", fail_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fake_anthropic)

    outcome = await llm_client.call_llm_with_attempts(
        "System",
        "Use provided data only",
        model="claude-3-5-sonnet-latest",
    )

    assert outcome.data is None
    assert outcome.provider is None
    assert outcome.model is None
    assert calls == [("anthropic", "claude-3-5-sonnet-latest")]
    assert outcome.attempts == [
        {
            "provider": "anthropic",
            "model": "claude-3-5-sonnet-latest",
            "status": "failed",
            "reason": "provider_error_or_invalid_json",
        },
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "status": "skipped",
            "reason": "anthropic_only_enabled",
        },
    ]


@pytest.mark.asyncio
async def test_call_llm_rejects_unknown_model_family_and_uses_gpt_fallback(monkeypatch):
    calls = []

    async def fake_openai(system_prompt, user_prompt, model, max_tokens):
        calls.append(("openai", model, system_prompt, user_prompt, max_tokens))
        return {"model": model}

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Unknown model families should not route to Anthropic")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    outcome = await llm_client.call_llm_with_attempts(
        "System",
        "Use provided data only",
        model="llama-3.1-70b",
    )

    assert outcome.data == {"model": "gpt-4o-mini"}
    assert outcome.provider == "openai"
    assert outcome.model == "gpt-4o-mini"
    assert [call[1] for call in calls] == ["gpt-4o-mini"]
    assert outcome.attempts == [
        {
            "provider": "unknown",
            "model": "llama-3.1-70b",
            "status": "skipped",
            "reason": "unsupported_model_family",
        },
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "status": "succeeded",
        },
    ]


@pytest.mark.asyncio
async def test_call_llm_records_provider_timeout(monkeypatch, caplog):
    async def slow_openai(*_args, **_kwargs):
        await asyncio.sleep(0.05)
        return {"should_not": "arrive"}

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Anthropic fallback should remain disabled")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "openai_api_key", "sk-openai-test")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_fallback_llm", False)
    monkeypatch.setattr(llm_client.settings, "anthropic_fallback_llm", "claude-3-5-sonnet-latest")
    monkeypatch.setattr(llm_client.settings, "llm_request_timeout_seconds", 0.001)
    monkeypatch.setattr(llm_client, "_call_openai", slow_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    outcome = await llm_client.call_llm_with_attempts("System", "Use provided data only")

    assert outcome.data is None
    assert outcome.provider is None
    assert outcome.model is None
    assert outcome.attempts == [
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "status": "failed",
            "reason": "provider_timeout",
        },
        {
            "provider": "anthropic",
            "model": "claude-3-5-sonnet-latest",
            "status": "skipped",
            "reason": "fallback_disabled",
        },
    ]
    assert "OpenAI LLM call timed out" in caplog.text


@pytest.mark.asyncio
async def test_call_llm_with_metadata_reports_successful_provider(monkeypatch):
    async def fake_openai(_system_prompt, _user_prompt, model, _max_tokens):
        return {"recommendations": [{"title": "Use GPT"}], "model": model}

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Anthropic should not be called when OpenAI succeeds")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    result = await llm_client.call_llm_with_metadata("System", "Use project evidence")

    assert result is not None
    assert result.provider == "openai"
    assert result.model == "gpt-4o-mini"
    assert result.data["model"] == "gpt-4o-mini"
    assert result.attempts == [{"provider": "openai", "model": "gpt-4o-mini", "status": "succeeded"}]


@pytest.mark.asyncio
async def test_call_llm_with_metadata_reports_anthropic_fallback(monkeypatch):
    async def fake_openai(*_args, **_kwargs):
        return None

    async def fake_anthropic(_system_prompt, _user_prompt, model, _max_tokens):
        return {"fallback": True, "model": model}

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_fallback_llm", True)
    monkeypatch.setattr(llm_client.settings, "anthropic_fallback_llm", "claude-3-5-sonnet-latest")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fake_anthropic)

    result = await llm_client.call_llm_with_metadata("System", "Use project evidence")

    assert result is not None
    assert result.provider == "anthropic"
    assert result.model == "claude-3-5-sonnet-latest"
    assert result.data["fallback"] is True
    assert [attempt["provider"] for attempt in result.attempts] == ["openai", "anthropic"]
    assert result.attempts[-1]["status"] == "succeeded"


@pytest.mark.asyncio
async def test_call_llm_rejects_invalid_anthropic_fallback_model(monkeypatch, caplog):
    async def fake_openai(*_args, **_kwargs):
        return None

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Invalid Anthropic fallback model should not be called")

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_fallback_llm", True)
    monkeypatch.setattr(llm_client.settings, "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(llm_client.settings, "anthropic_fallback_llm", "gpt-4o")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    result = await llm_client.call_llm_with_metadata("System", "Use project evidence")

    assert result is None
    assert "Anthropic fallback model is not a Claude model" in caplog.text


@pytest.mark.asyncio
async def test_call_llm_with_attempts_reports_failed_chain(monkeypatch):
    async def fake_openai(*_args, **_kwargs):
        return None

    async def fake_anthropic(*_args, **_kwargs):
        return None

    monkeypatch.setattr(llm_client.settings, "default_llm", "gpt-4o-mini")
    monkeypatch.setattr(llm_client.settings, "allow_anthropic_fallback_llm", True)
    monkeypatch.setattr(llm_client.settings, "openai_api_key", "sk-openai-test")
    monkeypatch.setattr(llm_client.settings, "anthropic_api_key", "sk-ant-test")
    monkeypatch.setattr(llm_client.settings, "anthropic_fallback_llm", "claude-3-5-sonnet-latest")
    monkeypatch.setattr(llm_client, "_call_openai", fake_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fake_anthropic)

    outcome = await llm_client.call_llm_with_attempts("System", "Use project evidence")

    assert outcome.data is None
    assert outcome.provider is None
    assert outcome.model is None
    assert outcome.attempts == [
        {
            "provider": "openai",
            "model": "gpt-4o-mini",
            "status": "failed",
            "reason": "provider_error_or_invalid_json",
        },
        {
            "provider": "anthropic",
            "model": "claude-3-5-sonnet-latest",
            "status": "failed",
            "reason": "provider_error_or_invalid_json",
        },
    ]


@pytest.mark.asyncio
async def test_call_llm_rejects_empty_default_model(monkeypatch, caplog):
    async def fail_openai(*_args, **_kwargs):
        raise AssertionError("Empty model should not be sent to OpenAI")

    async def fail_anthropic(*_args, **_kwargs):
        raise AssertionError("Empty model should not be sent to Anthropic")

    monkeypatch.setattr(llm_client.settings, "default_llm", " ")
    monkeypatch.setattr(llm_client, "_call_openai", fail_openai)
    monkeypatch.setattr(llm_client, "_call_anthropic", fail_anthropic)

    result = await llm_client.call_llm_with_metadata("System", "Use project evidence")

    assert result is None
    assert "No default LLM model configured" in caplog.text
