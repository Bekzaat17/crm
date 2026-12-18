"""Адаптеры провайдеров за узкими Protocol.

Anthropic — официальный SDK `anthropic`. OpenAI и Ollama — официальный SDK
`openai`: Ollama отдаёт OpenAI-совместимый API, поэтому один адаптер служит
обоим (а также LM Studio, vLLM и локальным серверам Whisper). Клиент SDK
передаётся в конструктор — тесты подменяют его, не трогая бизнес-логику.
Текст запросов и ответов в журнал не пишется.
"""

import json
from typing import Protocol

import anthropic
import openai


class ProviderError(Exception):
    """Ошибка провайдера: безопасный код для журнала и признак повтора."""

    def __init__(self, code: str, retryable: bool):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class TextModel(Protocol):
    model: str

    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        """Ответ модели строго по JSON-схеме."""


class Transcriber(Protocol):
    model: str

    def transcribe(self, audio: bytes, filename: str) -> str: ...


def _parse(text: str | None) -> dict:
    try:
        data = json.loads(text or "")
    except ValueError:
        raise ProviderError("invalid_json", True)
    if not isinstance(data, dict):
        raise ProviderError("invalid_json", True)
    return data


class AnthropicTextModel:
    """Структурированный ответ без автоматической смены модели."""

    def __init__(self, client: anthropic.Anthropic, model: str, effort="medium"):
        self.client = client
        self.model = model
        self.effort = effort

    def complete_json(self, system, prompt, schema):
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=1800,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except anthropic.RateLimitError:
            raise ProviderError("rate_limited", True)
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"http_{exc.status_code}", exc.status_code >= 500)
        except anthropic.APIConnectionError:
            raise ProviderError("connection", True)
        self.actual_model = getattr(response, "model", None)
        self.request_id = getattr(response, "_request_id", None) or getattr(
            response, "id", ""
        )
        usage = getattr(response, "usage", None)
        if usage and not getattr(usage, "cache_creation_input_tokens", 0):
            cached = getattr(usage, "cache_read_input_tokens", 0) or 0
            self.usage = (usage.input_tokens + cached, cached, usage.output_tokens)
        if response.stop_reason == "refusal":
            raise ProviderError("refused", False)
        if response.stop_reason == "max_tokens":
            raise ProviderError("too_long", False)
        text = next((b.text for b in response.content if b.type == "text"), None)
        return _parse(text)


def _openai_error(exc: Exception) -> ProviderError:
    if isinstance(exc, openai.RateLimitError):
        return ProviderError("rate_limited", True)
    if isinstance(exc, openai.APIStatusError):
        return ProviderError(f"http_{exc.status_code}", exc.status_code >= 500)
    return ProviderError("connection", True)


class OpenAICompatibleTextModel:
    def __init__(self, client: openai.OpenAI, model: str):
        self.client = client
        self.model = model

    def complete_json(self, system, prompt, schema):
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                max_completion_tokens=1800,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"}
                if schema is None
                else {
                    "type": "json_schema",
                    "json_schema": {"name": "result", "schema": schema, "strict": True},
                },
            )
        except (openai.APIStatusError, openai.APIConnectionError) as exc:
            raise _openai_error(exc)
        self.actual_model = getattr(response, "model", None)
        self.request_id = getattr(response, "_request_id", None) or getattr(
            response, "id", ""
        )
        usage = getattr(response, "usage", None)
        if usage:
            cached = (
                getattr(
                    getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
                )
                or 0
            )
            self.usage = (usage.prompt_tokens, cached, usage.completion_tokens)
        choice = response.choices[0]
        if choice.finish_reason == "content_filter":
            raise ProviderError("refused", False)
        if choice.finish_reason == "length":
            raise ProviderError("too_long", False)
        return _parse(choice.message.content)


class OpenAICompatibleTranscriber:
    """Распознавание речи: OpenAI или локальный сервер Whisper с тем же API."""

    def __init__(self, client: openai.OpenAI, model: str, language="ru"):
        self.client = client
        self.model = model
        self.language = language

    def transcribe(self, audio, filename):
        try:
            result = self.client.audio.transcriptions.create(
                file=(filename, audio), model=self.model, language=self.language
            )
        except (openai.APIStatusError, openai.APIConnectionError) as exc:
            raise _openai_error(exc)
        self.received = True
        self.request_id = getattr(result, "_request_id", "")
        text = (getattr(result, "text", "") or "").strip()
        if not text:
            raise ProviderError("empty_transcript", False)
        return text
