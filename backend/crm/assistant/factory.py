"""Наборы провайдеров (Abstract Factory).

Набор создаёт согласованное семейство: текстовую модель и распознавание речи
одного провайдера с общими адресом, ключом и тайм-аутом. Провайдер выбирает
сервер (`CRM_AI_*` в окружении), а не компания: ключи не хранятся в БД.

- ollama — модель на сервере организации, данные не покидают её контур;
  речь распознаёт собственный сервер Whisper (`CRM_AI_TRANSCRIBE_URL`);
- openai — OpenAI; речь распознаёт он же;
- anthropic — Claude; Anthropic не распознаёт речь, поэтому для звонков нужен
  отдельный OpenAI-совместимый сервис распознавания.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

import anthropic
import openai
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .providers import (
    AnthropicTextModel,
    OpenAICompatibleTextModel,
    OpenAICompatibleTranscriber,
    TextModel,
    Transcriber,
)


@dataclass(frozen=True)
class AssistantConfig:
    provider: str = ""
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    transcribe_url: str = ""
    transcribe_model: str = ""
    transcribe_api_key: str = ""
    timeout: float = 180.0

    @classmethod
    def from_settings(cls):
        return cls(**getattr(settings, "CRM_AI", {}))


class ProviderKit(ABC):
    name: str
    label: str
    # Данные уходят за пределы сервера организации — нужно согласие компании.
    external: bool

    def __init__(self, config: AssistantConfig):
        self.config = config
        self.profile = "system"
        self.managed = False

    @property
    def metered(self):
        return self.managed or self.external

    @abstractmethod
    def text_model(self) -> TextModel: ...

    def transcriber(self) -> Transcriber | None:
        if not self.config.transcribe_model:
            return None
        client = openai.OpenAI(
            base_url=self.config.transcribe_url or None,
            api_key=self.config.transcribe_api_key or "not-needed",
            max_retries=0,
            timeout=self.config.timeout,
        )
        return OpenAICompatibleTranscriber(client, self.config.transcribe_model)


class AnthropicKit(ProviderKit):
    name, label, external = "anthropic", "Anthropic (Claude)", True
    DEFAULT_MODEL = "claude-opus-5-5"

    def text_model(self):
        client = anthropic.Anthropic(
            api_key=self.config.api_key or None,
            max_retries=0,
            timeout=self.config.timeout,
        )
        return AnthropicTextModel(client, self.config.model or self.DEFAULT_MODEL)


class OpenAIKit(ProviderKit):
    name, label, external = "openai", "OpenAI", True
    default_base_url = ""

    def _client(self):
        return openai.OpenAI(
            base_url=self.config.base_url or self.default_base_url or None,
            api_key=self.config.api_key or "not-needed",
            max_retries=0,
            timeout=self.config.timeout,
        )

    def text_model(self):
        return OpenAICompatibleTextModel(self._client(), self.config.model)

    def transcriber(self):
        if not self.config.transcribe_model:
            return None
        if self.config.transcribe_url:
            return super().transcriber()
        return OpenAICompatibleTranscriber(self._client(), self.config.transcribe_model)


class OllamaKit(OpenAIKit):
    name, label = "ollama", "Ollama (сервер организации)"
    default_base_url = "http://127.0.0.1:11434/v1"

    @property
    def external(self):
        from urllib.parse import urlsplit

        return any(
            url and urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1")
            for url in (self.config.base_url, self.config.transcribe_url)
        )

    def transcriber(self):
        # Распознавание тоже внутри контура: без своего сервера Whisper звонки
        # не разбираются, а не уходят во внешний сервис.
        if not self.config.transcribe_url:
            return None
        return super().transcriber()


KITS: dict[str, type[ProviderKit]] = {
    kit.name: kit for kit in (OllamaKit, OpenAIKit, AnthropicKit)
}


def kit_for(config: AssistantConfig) -> ProviderKit | None:
    """Набор провайдера из настроек; None — помощник на сервере не настроен."""
    if not config.provider:
        return None
    kit = KITS.get(config.provider)
    if kit is None:
        raise ImproperlyConfigured(f"Неизвестный провайдер ИИ: {config.provider}.")
    if kit is not AnthropicKit and not config.model:
        raise ImproperlyConfigured("Укажите модель ИИ в CRM_AI_MODEL.")
    return kit(config)
