"""Наборы провайдеров каналов (Abstract Factory).

Набор создаёт согласованное семейство операций одного провайдера: проверку
подписи вебхука, разбор входящих сообщений в общий вид (`Inbound`), отправку
ответа и подключение. Транспорт передаётся снаружи — тесты подменяют его.
"""

import hashlib
import hmac
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.utils import timezone

from crm.conversations.models import Source
from crm.core.crypto import decrypt, encrypt
from crm.core.errors import ApiError
from crm.core.tokens import digest
from crm.notifications.telegram import BotApiClient, TelegramError

from .graph import GraphApiClient, GraphError
from .models import ChannelAccount

Provider = ChannelAccount.Provider
MAX_TEXT = 4000


@dataclass(frozen=True)
class Inbound:
    """Входящее сообщение в общем виде, независимо от провайдера."""

    chat_id: str
    external_id: str
    name: str
    phone: str
    text: str
    sent_at: datetime
    has_attachment: bool


class DeliveryError(Exception):
    def __init__(self, code, retryable, retry_after=0):
        super().__init__(code)
        self.code, self.retryable, self.retry_after = code, retryable, retry_after


def _text(value, limit=MAX_TEXT):
    return value.strip()[:limit] if isinstance(value, str) else ""


class ChannelKit(ABC):
    provider: str
    source: str
    label: str

    def __init__(self, account: ChannelAccount, credentials: dict, transport=None):
        self.account = account
        self.credentials = credentials
        self.transport = transport or self.default_transport()

    @abstractmethod
    def default_transport(self): ...

    @abstractmethod
    def verify(self, headers, body: bytes) -> bool:
        """Запрос вебхука действительно от провайдера."""

    @abstractmethod
    def parse(self, payload: dict) -> list[Inbound]: ...

    @abstractmethod
    def send(self, chat_id: str, text: str) -> str:
        """Отправить текст; вернуть идентификатор сообщения у провайдера."""

    @abstractmethod
    def identify(self) -> dict:
        """Видимые сведения о канале: {"external_id", "name"}."""

    def connect(self, webhook_url: str, secret: str):
        """Направить вебхук провайдера в CRM (если провайдер это позволяет)."""

    @classmethod
    def check_reply_window(cls, last_inbound_at):
        """Можно ли сейчас ответить свободным текстом."""


class TelegramKit(ChannelKit):
    provider, source, label = Provider.TELEGRAM, Source.TELEGRAM, "Telegram"
    TOKEN = re.compile(r"^\d{5,}:[\w-]{30,}$")
    ATTACHMENTS = ("photo", "document", "voice", "audio", "video", "sticker")

    @classmethod
    def clean_credentials(cls, data):
        token = _text(data.get("token"), 200)
        if not cls.TOKEN.match(token):
            raise ApiError("Укажите токен бота из @BotFather.")
        return {"token": token}

    def default_transport(self):
        return BotApiClient(self.credentials["token"])

    def verify(self, headers, body):
        secret = headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        expected = self.account.webhook_secret_hash
        return bool(secret and expected) and hmac.compare_digest(
            digest(secret), expected
        )

    def parse(self, payload):
        message = payload.get("message") if isinstance(payload, dict) else None
        if not isinstance(message, dict):
            return []
        chat = message.get("chat") or {}
        if chat.get("type") != "private":
            return []
        sender = message.get("from") or {}
        name = " ".join(
            filter(None, [sender.get("first_name"), sender.get("last_name")])
        ) or _text(sender.get("username"), 120)
        contact = message.get("contact") or {}
        return [
            Inbound(
                chat_id=str(chat.get("id")),
                external_id=str(message.get("message_id")),
                name=_text(name, 200),
                phone=_text(contact.get("phone_number"), 40),
                text=_text(message.get("text") or message.get("caption")),
                sent_at=datetime.fromtimestamp(int(message.get("date", 0)), UTC),
                has_attachment=any(key in message for key in self.ATTACHMENTS),
            )
        ]

    def send(self, chat_id, text):
        try:
            result = self.transport.send_message(int(chat_id), text)
        except TelegramError as exc:
            retryable = exc.status in (0, 429) or exc.status >= 500
            raise DeliveryError(exc.code, retryable, exc.retry_after)
        return str((result or {}).get("message_id", ""))

    def identify(self):
        try:
            me = self.transport.get_me()
        except TelegramError:
            raise ApiError("Telegram не принял токен бота. Проверьте его в @BotFather.")
        username = _text(me.get("username"), 120)
        return {"external_id": username, "name": f"@{username}"}

    def connect(self, webhook_url, secret):
        try:
            # Без HTTPS (локальная разработка) Telegram не примет вебхук:
            # тогда сообщения забирает команда poll_channels.
            if webhook_url.startswith("https://"):
                self.transport.set_webhook(webhook_url, secret)
            else:
                self.transport.delete_webhook()
        except TelegramError:
            raise ApiError("Telegram не принял адрес вебхука. Повторите позже.")


class WhatsAppKit(ChannelKit):
    provider, source, label = Provider.WHATSAPP, Source.WHATSAPP, "WhatsApp"
    # Свободный текст — только в течение суток после сообщения клиента.
    REPLY_WINDOW = timedelta(hours=24)

    @classmethod
    def clean_credentials(cls, data):
        phone_number_id = _text(data.get("phone_number_id"), 40)
        if not phone_number_id.isdigit():
            raise ApiError("Укажите Phone number ID из кабинета Meta.")
        token, secret = (
            _text(data.get("access_token"), 1000),
            _text(data.get("app_secret"), 200),
        )
        if not token or not secret:
            raise ApiError("Укажите ключ доступа и секрет приложения Meta.")
        return {
            "phone_number_id": phone_number_id,
            "access_token": token,
            "app_secret": secret,
        }

    def default_transport(self):
        return GraphApiClient(self.credentials["access_token"])

    def verify(self, headers, body):
        signature = headers.get("X-Hub-Signature-256", "")
        expected = hmac.new(
            self.credentials["app_secret"].encode(), body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(signature, f"sha256={expected}")

    def parse(self, payload):
        items = []
        entries = payload.get("entry") if isinstance(payload, dict) else None
        for entry in entries or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                metadata = value.get("metadata") or {}
                if metadata.get("phone_number_id") != self.account.external_id:
                    continue
                names = {
                    c.get("wa_id"): (c.get("profile") or {}).get("name", "")
                    for c in value.get("contacts") or []
                }
                for message in value.get("messages") or []:
                    kind = message.get("type")
                    body = (message.get(kind) or {}) if kind else {}
                    sender = str(message.get("from", ""))
                    items.append(
                        Inbound(
                            chat_id=sender,
                            external_id=_text(message.get("id"), 200),
                            name=_text(names.get(sender), 200),
                            phone=f"+{sender}" if sender.isdigit() else "",
                            text=_text(body.get("body") or body.get("caption")),
                            sent_at=datetime.fromtimestamp(
                                int(message.get("timestamp", 0)), UTC
                            ),
                            has_attachment=kind not in ("text", None),
                        )
                    )
        return items

    def send(self, chat_id, text):
        try:
            result = self.transport.send_text(
                self.credentials["phone_number_id"], chat_id, text
            )
        except GraphError as exc:
            retryable = exc.status in (0, 429) or exc.status >= 500
            raise DeliveryError(exc.code, retryable)
        messages = (result or {}).get("messages") or [{}]
        return _text(messages[0].get("id"), 200)

    def identify(self):
        # Вебхук WhatsApp администратор указывает в кабинете Meta сам.
        return {"external_id": self.credentials["phone_number_id"], "name": ""}

    @classmethod
    def check_reply_window(cls, last_inbound_at):
        if not last_inbound_at or timezone.now() - last_inbound_at > cls.REPLY_WINDOW:
            raise ApiError(
                "Клиент писал больше суток назад: WhatsApp разрешает ответить "
                "только шаблоном. Позвоните или напишите с рабочего телефона.",
                409,
            )


KITS: dict[str, type[ChannelKit]] = {
    kit.provider: kit for kit in (TelegramKit, WhatsAppKit)
}


def kit_class(provider) -> type[ChannelKit]:
    kit = KITS.get(provider)
    if kit is None:
        raise ApiError("Выберите канал: Telegram-бот или WhatsApp Business.")
    return kit


def kit_for(account: ChannelAccount, transport=None) -> ChannelKit:
    credentials = json.loads(decrypt(account.credentials))
    return kit_class(account.provider)(account, credentials, transport)


def seal(credentials: dict) -> str:
    return encrypt(json.dumps(credentials))
