"""LLM client layer.

Every model call in the project goes through `generate_structured()`. It:
  1. enforces a daily call cap (protects your free-tier quota),
  2. calls the configured provider (Gemini now, Ollama later),
  3. validates the reply against a Pydantic schema,
  4. retries once with error feedback if the reply is not valid,
  5. logs every attempt to LLMCallLog (tokens, latency, cost, success).

Providers are small classes with one method, so adding Ollama later means writing one class.
"""

import logging
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from django.conf import settings
from django.utils import timezone
from google import genai
from google.genai import types
from pydantic import BaseModel

from agent.models import LLMCallLog

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------------- errors
class LLMError(Exception):
    """Base class for all LLM layer errors."""


class LLMConfigError(LLMError):
    """Missing or invalid configuration (for example no API key)."""


class LLMProviderError(LLMError):
    """The provider request failed (network, quota, server error)."""


class LLMOutputError(LLMError):
    """The model kept returning output that does not match the schema."""


class LLMBudgetExceeded(LLMError):
    """The daily call cap was reached."""


# ------------------------------------------------------------------------- providers
@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider(Protocol):
    name: str
    model: str

    def generate(self, *, system: str, prompt: str, schema: type[BaseModel]) -> LLMResponse: ...


class GeminiProvider:
    """Google Gemini through the google-genai SDK, asking for JSON that matches the schema."""

    name = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None):
        key = api_key if api_key is not None else settings.GEMINI_API_KEY
        if not key:
            raise LLMConfigError(
                "GEMINI_API_KEY is not set. Create a key in Google AI Studio and put it in .env."
            )
        self.model = model or settings.GEMINI_MODEL
        timeout_ms = int(settings.LLM_TIMEOUT_SECONDS) * 1000
        # Newer SDK versions default to API "v1", which rejects system instructions.
        # Pin v1beta (override with GEMINI_API_VERSION in settings if Google changes this).
        api_version = getattr(settings, "GEMINI_API_VERSION", "v1beta")
        self._client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(api_version=api_version, timeout=timeout_ms),
        )

    def generate(self, *, system: str, prompt: str, schema: type[BaseModel]) -> LLMResponse:
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.2,
        )
        try:
            response = self._client.models.generate_content(
                model=self.model, contents=prompt, config=config
            )
        except Exception as exc:  # SDK raises several error types; treat them all the same
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc

        usage = response.usage_metadata
        return LLMResponse(
            text=response.text or "",
            model=self.model,
            input_tokens=(usage.prompt_token_count or 0) if usage else 0,
            output_tokens=(usage.candidates_token_count or 0) if usage else 0,
        )


def get_provider(name: str | None = None) -> LLMProvider:
    name = (name or settings.LLM_PROVIDER).strip().lower()
    if name == "gemini":
        return GeminiProvider()
    if name == "ollama":
        raise LLMConfigError("The Ollama provider is not built yet. Set LLM_PROVIDER=gemini.")
    raise LLMConfigError(f"Unknown LLM_PROVIDER '{name}'. Use 'gemini' (or 'ollama' later).")


# ------------------------------------------------------------------------------ helpers
_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _extract_json(text: str) -> str:
    """Strip markdown fences and surrounding chatter that some models add around JSON."""
    text = text.strip()
    fenced = _FENCE_RE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith(("{", "[")):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return text


def _short(error: Exception, limit: int = 500) -> str:
    message = " ".join(str(error).split())
    return message[:limit]


def _retry_prompt(original_prompt: str, error: str) -> str:
    return (
        f"{original_prompt}\n\n---\n"
        "Your previous reply could not be used.\n"
        f"Problem: {error}\n"
        "Reply again with ONLY valid JSON that matches the required schema, no extra text."
    )


def _estimate_cost(input_tokens: int, output_tokens: int) -> Decimal:
    per_in = Decimal(str(settings.LLM_PRICE_PER_1M_INPUT))
    per_out = Decimal(str(settings.LLM_PRICE_PER_1M_OUTPUT))
    cost = (per_in * input_tokens + per_out * output_tokens) / Decimal(1_000_000)
    return cost.quantize(Decimal("0.000001"))


def _enforce_daily_cap() -> None:
    cap = int(settings.LLM_MAX_CALLS_PER_DAY)
    if cap <= 0:
        return
    start_of_day = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    used = LLMCallLog.objects.filter(created_at__gte=start_of_day).count()
    if used >= cap:
        raise LLMBudgetExceeded(
            f"Daily LLM call cap reached ({used}/{cap}). "
            "Raise LLM_MAX_CALLS_PER_DAY in .env or try again tomorrow."
        )


def _log_call(
    *,
    user,
    purpose: str,
    model: str,
    prompt_version: str,
    latency_ms: int,
    success: bool,
    input_tokens: int = 0,
    output_tokens: int = 0,
    error: str = "",
) -> None:
    LLMCallLog.objects.create(
        user=user,
        purpose=purpose,
        model=model,
        prompt_version=prompt_version,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        cost_estimate=_estimate_cost(input_tokens, output_tokens),
        success=success,
        error=error,
    )


# ----------------------------------------------------------------------------- main API
def generate_structured[T: BaseModel](
    *,
    purpose: str,
    system: str,
    prompt: str,
    schema: type[T],
    user=None,
    prompt_version: str = "",
    provider: LLMProvider | None = None,
    max_attempts: int = 2,
) -> T:
    """Call the model and return a validated instance of `schema`.

    Raises LLMBudgetExceeded, LLMConfigError, LLMProviderError or LLMOutputError.
    """
    _enforce_daily_cap()
    provider = provider or get_provider()

    current_prompt = prompt
    last_error = ""

    for attempt in range(1, max_attempts + 1):
        started = time.monotonic()
        try:
            response = provider.generate(system=system, prompt=current_prompt, schema=schema)
        except LLMProviderError as exc:
            _log_call(
                user=user,
                purpose=purpose,
                model=provider.model,
                prompt_version=prompt_version,
                latency_ms=int((time.monotonic() - started) * 1000),
                success=False,
                error=_short(exc),
            )
            raise
        latency_ms = int((time.monotonic() - started) * 1000)

        try:
            # pydantic's ValidationError is a ValueError, so this covers bad JSON and bad shape
            result = schema.model_validate_json(_extract_json(response.text))
        except ValueError as exc:
            last_error = _short(exc)
            logger.warning("LLM output invalid (%s, attempt %d): %s", purpose, attempt, last_error)
            _log_call(
                user=user,
                purpose=purpose,
                model=response.model,
                prompt_version=prompt_version,
                latency_ms=latency_ms,
                success=False,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                error=last_error,
            )
            current_prompt = _retry_prompt(prompt, last_error)
            continue

        _log_call(
            user=user,
            purpose=purpose,
            model=response.model,
            prompt_version=prompt_version,
            latency_ms=latency_ms,
            success=True,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
        )
        return result

    raise LLMOutputError(
        f"Model output did not match the schema after {max_attempts} attempts: {last_error}"
    )