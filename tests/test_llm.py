import json
from decimal import Decimal
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pydantic import BaseModel

from agent.llm import (
    GeminiProvider,
    LLMBudgetExceeded,
    LLMConfigError,
    LLMOutputError,
    LLMProviderError,
    LLMResponse,
    _extract_json,
    generate_structured,
    get_provider,
)
from agent.models import LLMCallLog
from agent.prompt_loader import load_prompt


class Person(BaseModel):
    name: str
    age: int


GOOD = json.dumps({"name": "Amar", "age": 27})


class FakeProvider:
    """Stands in for a real model: returns queued replies and records what it was asked."""

    name = "fake"
    model = "fake-model"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def generate(self, *, system, prompt, schema):
        self.calls.append({"system": system, "prompt": prompt, "schema": schema})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, LLMResponse):
            return reply
        return LLMResponse(
            text=reply, model=self.model, input_tokens=10, output_tokens=5
        )


def run(provider, **kwargs):
    return generate_structured(
        purpose="test_purpose",
        system="sys",
        prompt="give me a person",
        schema=Person,
        provider=provider,
        **kwargs,
    )


# --------------------------------------------------------------- generate_structured
def test_valid_reply_returns_model_and_logs_success(db, user):
    provider = FakeProvider([GOOD])
    result = run(provider, user=user, prompt_version="v1")

    assert result == Person(name="Amar", age=27)
    log = LLMCallLog.objects.get()
    assert log.success is True
    assert log.purpose == "test_purpose"
    assert log.model == "fake-model"
    assert log.prompt_version == "v1"
    assert (log.input_tokens, log.output_tokens) == (10, 5)
    assert log.user == user


def test_invalid_json_is_retried_once_then_succeeds(db):
    provider = FakeProvider(["this is not json", GOOD])
    result = run(provider)

    assert result.name == "Amar"
    assert len(provider.calls) == 2
    logs = list(LLMCallLog.objects.order_by("id"))
    assert [log.success for log in logs] == [False, True]
    assert logs[0].error  # the failure reason is recorded


def test_wrong_shape_is_retried(db):
    provider = FakeProvider([json.dumps({"name": "Amar", "age": "not a number"}), GOOD])
    assert run(provider).age == 27
    assert len(provider.calls) == 2


def test_retry_prompt_contains_the_error_and_original_prompt(db):
    provider = FakeProvider(["nope", GOOD])
    run(provider)

    retry_prompt = provider.calls[1]["prompt"]
    assert "give me a person" in retry_prompt
    assert "could not be used" in retry_prompt
    assert "only valid json" in retry_prompt.lower()


def test_gives_up_after_max_attempts(db):
    provider = FakeProvider(["bad", "still bad"])
    with pytest.raises(LLMOutputError):
        run(provider)

    assert len(provider.calls) == 2
    assert LLMCallLog.objects.filter(success=False).count() == 2


def test_max_attempts_can_be_changed(db):
    provider = FakeProvider(["bad", "bad", GOOD])
    assert run(provider, max_attempts=3).name == "Amar"


def test_provider_error_is_logged_and_not_retried(db):
    provider = FakeProvider([LLMProviderError("quota exceeded")])
    with pytest.raises(LLMProviderError):
        run(provider)

    assert len(provider.calls) == 1
    log = LLMCallLog.objects.get()
    assert log.success is False
    assert "quota exceeded" in log.error


def test_markdown_fenced_json_is_accepted(db):
    provider = FakeProvider([f"```json\n{GOOD}\n```"])
    assert run(provider).name == "Amar"
    assert len(provider.calls) == 1


def test_cost_estimate_uses_price_settings(db, settings):
    settings.LLM_PRICE_PER_1M_INPUT = 1.0
    settings.LLM_PRICE_PER_1M_OUTPUT = 4.0
    reply = LLMResponse(
        text=GOOD, model="m", input_tokens=1_000_000, output_tokens=500_000
    )
    run(FakeProvider([reply]))

    assert LLMCallLog.objects.get().cost_estimate == Decimal("3.000000")


def test_free_tier_cost_is_zero(db):
    run(FakeProvider([GOOD]))
    assert LLMCallLog.objects.get().cost_estimate == Decimal("0")


# ------------------------------------------------------------------------ daily cap
def test_daily_cap_blocks_calls_without_hitting_the_provider(db, settings):
    settings.LLM_MAX_CALLS_PER_DAY = 2
    LLMCallLog.objects.create(purpose="x", model="m")
    LLMCallLog.objects.create(purpose="x", model="m")
    provider = FakeProvider([GOOD])

    with pytest.raises(LLMBudgetExceeded):
        run(provider)
    assert provider.calls == []


def test_cap_of_zero_means_unlimited(db, settings):
    settings.LLM_MAX_CALLS_PER_DAY = 0
    for _ in range(5):
        LLMCallLog.objects.create(purpose="x", model="m")
    assert run(FakeProvider([GOOD])).name == "Amar"


# --------------------------------------------------------------------- _extract_json
@pytest.mark.parametrize(
    "raw, expected",
    [
        ('{"a": 1}', '{"a": 1}'),
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ('```\n{"a": 1}\n```', '{"a": 1}'),
        ('Sure! Here you go: {"a": 1} Hope that helps.', '{"a": 1}'),
        ("  [1, 2]  ", "[1, 2]"),
    ],
)
def test_extract_json(raw, expected):
    assert _extract_json(raw) == expected


# ---------------------------------------------------------------------- GeminiProvider
def fake_gemini_response(text=GOOD, prompt_tokens=12, output_tokens=7):
    response = MagicMock()
    response.text = text
    response.usage_metadata.prompt_token_count = prompt_tokens
    response.usage_metadata.candidates_token_count = output_tokens
    return response


def test_gemini_requires_an_api_key(settings):
    settings.GEMINI_API_KEY = ""
    with pytest.raises(LLMConfigError):
        GeminiProvider()


def test_gemini_sends_json_config_and_reads_usage():
    with patch("agent.llm.genai.Client") as client_cls:
        client = client_cls.return_value
        client.models.generate_content.return_value = fake_gemini_response()

        provider = GeminiProvider(api_key="test-key", model="gemini-test")
        reply = provider.generate(system="sys", prompt="hi", schema=Person)

    assert reply.text == GOOD
    assert (reply.input_tokens, reply.output_tokens) == (12, 7)
    assert reply.model == "gemini-test"

    kwargs = client.models.generate_content.call_args.kwargs
    assert kwargs["model"] == "gemini-test"
    assert kwargs["contents"] == "hi"
    assert kwargs["config"].response_mime_type == "application/json"
    assert kwargs["config"].system_instruction == "sys"


def test_gemini_pins_api_version_v1beta():
    with patch("agent.llm.genai.Client") as client_cls:
        GeminiProvider(api_key="test-key")

    http_options = client_cls.call_args.kwargs["http_options"]
    assert http_options.api_version == "v1beta"


def test_gemini_wraps_sdk_errors():
    with patch("agent.llm.genai.Client") as client_cls:
        client_cls.return_value.models.generate_content.side_effect = RuntimeError(
            "boom"
        )
        provider = GeminiProvider(api_key="test-key")
        with pytest.raises(LLMProviderError, match="boom"):
            provider.generate(system="s", prompt="p", schema=Person)


def test_end_to_end_with_mocked_gemini(db):
    with patch("agent.llm.genai.Client") as client_cls:
        client_cls.return_value.models.generate_content.return_value = (
            fake_gemini_response()
        )
        result = generate_structured(
            purpose="e2e",
            system="s",
            prompt="p",
            schema=Person,
            provider=GeminiProvider(api_key="test-key"),
        )
    assert result.name == "Amar"
    assert LLMCallLog.objects.get().input_tokens == 12


# ------------------------------------------------------------------------ get_provider
def test_get_provider_unknown_name():
    with pytest.raises(LLMConfigError, match="Unknown"):
        get_provider("nonsense")


def test_get_provider_ollama_not_built_yet():
    with pytest.raises(LLMConfigError, match="not built yet"):
        get_provider("ollama")


def test_get_provider_reads_setting(settings):
    settings.LLM_PROVIDER = "gemini"
    settings.GEMINI_API_KEY = "test-key"
    with patch("agent.llm.genai.Client"):
        assert get_provider().name == "gemini"


# ------------------------------------------------------------------------ prompt loader
def test_load_prompt_reads_file(tmp_path, monkeypatch):
    (tmp_path / "demo_v1.md").write_text("  Hello prompt  \n", encoding="utf-8")
    monkeypatch.setattr("agent.prompt_loader.PROMPT_DIR", tmp_path)
    assert load_prompt("demo_v1") == "Hello prompt"


def test_load_prompt_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr("agent.prompt_loader.PROMPT_DIR", tmp_path)
    with pytest.raises(FileNotFoundError):
        load_prompt("missing_v1")


@pytest.mark.parametrize("bad", ["../secrets", "a/b", "Upper", "with space", ""])
def test_load_prompt_rejects_unsafe_names(bad):
    with pytest.raises(ValueError):
        load_prompt(bad)


# ------------------------------------------------------------------- llm_check command
def test_llm_check_command_prints_result(db):
    provider = FakeProvider([json.dumps({"greeting": "Hello!", "favorite_number": 7})])
    out = StringIO()
    with patch("agent.llm.get_provider", return_value=provider):
        call_command("llm_check", stdout=out)

    output = out.getvalue()
    assert "LLM call worked" in output
    assert "Hello!" in output
    assert "tokens in/out: 10/5" in output


def test_llm_check_command_reports_config_errors(db, settings):
    settings.GEMINI_API_KEY = ""
    settings.LLM_PROVIDER = "gemini"
    with pytest.raises(CommandError, match="GEMINI_API_KEY"):
        call_command("llm_check")
