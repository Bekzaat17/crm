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

from . import waha
from .graph import GraphApiClient, GraphError, InstagramApiClient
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
    outgoing: bool = False
    lid: str = ""


class DeliveryError(Exception):
    def __init__(self, code, retryable, retry_after=0):
        super().__init__(code)
        self.code, self.retryable, self.retry_after = code, retryable, retry_after


def _text(value, limit=MAX_TEXT):
    return value.strip()[:limit] if isinstance(value, str) else ""


def _graph_failure(exc: GraphError):
    retryable = exc.status in (0, 429) or exc.status >= 500
    return DeliveryError(exc.code, retryable)


class ChannelKit(ABC):
    """Семейство операций провайдера и его правила.

    Правила (окно ответа, шаблоны, подписка) — атрибуты класса: их читают
    сервисы и сериализаторы через `kit_class` без ключей провайдера.
    """

    provider: str
    source: str
    label: str
    # Вебхук настраивается в кабинете Meta: нужен токен проверки подписки.
    subscription = False
    # Сколько после сообщения клиента разрешён свободный текст; None — всегда.
    reply_window: timedelta | None = None
    # Что сказать менеджеру, когда окно свободного ответа закрыто.
    closed_window = ""
    # Можно ли ответить одобренным шаблоном, когда окно закрыто.
    supports_templates = False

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

    def send_template(self, chat_id: str, template: dict) -> str:
        raise DeliveryError("templates_unsupported", retryable=False)

    @classmethod
    def check_text(cls, text: str):
        """Ограничения провайдера на ответ свободным текстом."""

    @classmethod
    def window_open(cls, last_inbound_at, now=None) -> bool:
        """Можно ли сейчас ответить свободным текстом."""
        if cls.reply_window is None:
            return True
        return bool(last_inbound_at) and (
            (now or timezone.now()) - last_inbound_at <= cls.reply_window
        )


class MetaKit(ChannelKit):
    """Каналы Meta: подпись вебхука секретом приложения, подписка в кабинете,
    свободный ответ — только в течение суток после сообщения клиента."""

    subscription = True
    reply_window = timedelta(hours=24)

    def verify(self, headers, body):
        signature = headers.get("X-Hub-Signature-256", "")
        expected = hmac.new(
            self.credentials["app_secret"].encode(), body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(signature, f"sha256={expected}")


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


class WhatsAppKit(MetaKit):
    provider, source, label = Provider.WHATSAPP, Source.WHATSAPP, "WhatsApp"
    supports_templates = True
    closed_window = (
        "Клиент писал больше суток назад: WhatsApp разрешает ответить только "
        "одобренным шаблоном (их добавляют в настройках канала). Или позвоните "
        "клиенту."
    )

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

    @staticmethod
    def _message_id(result):
        messages = (result or {}).get("messages") or [{}]
        return _text(messages[0].get("id"), 200)

    def send(self, chat_id, text):
        try:
            result = self.transport.send_text(
                self.credentials["phone_number_id"], chat_id, text
            )
        except GraphError as exc:
            raise _graph_failure(exc)
        return self._message_id(result)

    def send_template(self, chat_id, template):
        try:
            result = self.transport.send_template(
                self.credentials["phone_number_id"],
                chat_id,
                template["name"],
                template["language"],
                template["params"],
            )
        except GraphError as exc:
            raise _graph_failure(exc)
        return self._message_id(result)

    def identify(self):
        # Вебхук WhatsApp администратор указывает в кабинете Meta сам.
        return {"external_id": self.credentials["phone_number_id"], "name": ""}


class InstagramKit(MetaKit):
    """Instagram API с входом через Instagram: Direct профессионального аккаунта.

    Имени собеседника во вебхуке нет — заявка создаётся как «Клиент из
    Instagram», менеджер уточняет его в карточке.
    """

    provider, source, label = Provider.INSTAGRAM, Source.INSTAGRAM, "Instagram"
    MAX_BYTES = 1000
    closed_window = (
        "Клиент писал больше суток назад: Instagram разрешает ответить только в "
        "течение суток после его сообщения. Позвоните клиенту или дождитесь "
        "нового сообщения."
    )

    @classmethod
    def clean_credentials(cls, data):
        token, secret = (
            _text(data.get("access_token"), 1000),
            _text(data.get("app_secret"), 200),
        )
        if not token or not secret:
            raise ApiError("Укажите ключ доступа Instagram и секрет приложения Meta.")
        return {"access_token": token, "app_secret": secret}

    def default_transport(self):
        return InstagramApiClient(self.credentials["access_token"])

    def parse(self, payload):
        if not isinstance(payload, dict) or payload.get("object") != "instagram":
            return []
        items = []
        for entry in payload.get("entry") or []:
            if str(entry.get("id")) != self.account.external_id:
                continue
            for event in entry.get("messaging") or []:
                message = event.get("message")
                # Эхо — сообщения самого аккаунта, в том числе ответы из CRM.
                if not isinstance(message, dict) or message.get("is_echo"):
                    continue
                if message.get("is_deleted") or not message.get("mid"):
                    continue
                items.append(
                    Inbound(
                        chat_id=str((event.get("sender") or {}).get("id", "")),
                        external_id=_text(message.get("mid"), 200),
                        name="",
                        phone="",
                        text=_text(message.get("text")),
                        sent_at=datetime.fromtimestamp(
                            int(event.get("timestamp", 0)) / 1000, UTC
                        ),
                        has_attachment=bool(message.get("attachments")),
                    )
                )
        return items

    def send(self, chat_id, text):
        try:
            result = self.transport.send_text(chat_id, text)
        except GraphError as exc:
            raise _graph_failure(exc)
        return _text((result or {}).get("message_id"), 200)

    def identify(self):
        try:
            me = self.transport.me()
        except GraphError:
            raise ApiError(
                "Instagram не принял ключ доступа. Проверьте его в кабинете Meta."
            )
        account_id = _text(str(me.get("user_id") or me.get("id") or ""), 120)
        if not account_id:
            raise ApiError("Instagram не вернул идентификатор аккаунта.")
        username = _text(me.get("username"), 120)
        return {
            "external_id": account_id,
            "name": f"@{username}" if username else "",
        }

    @classmethod
    def check_text(cls, text):
        if len(text.encode()) > cls.MAX_BYTES:
            raise ApiError(
                "Instagram принимает сообщения до 1000 байт — примерно 500 "
                "символов кириллицей. Сократите ответ."
            )


class WahaKit(ChannelKit):
    provider, source, label = Provider.WAHA, Source.WHATSAPP, "WhatsApp"

    def default_transport(self):
        return waha.Client(self.account)

    def verify(self, headers, body):
        signature = headers.get("X-Webhook-Hmac", "")
        expected = hmac.new(
            self.credentials["hook"].encode(), body, hashlib.sha512
        ).hexdigest()
        return (
            isinstance(signature, str)
            and signature.isascii()
            and hmac.compare_digest(signature, expected)
        )

    def identify(self):
        raise ApiError("Используйте подключение по QR.")

    def parse(self, payload):
        if (
            not isinstance(payload, dict)
            or payload.get("event") != "message.any"
            or payload.get("session") != "default"
        ):
            return []
        msg = payload.get("payload")
        if not isinstance(msg, dict) or type(msg.get("fromMe")) is not bool:
            return []
        outgoing = msg["fromMe"]
        if (
            msg.get("isGroupStatus")
            or msg.get("participant")
            or (outgoing and msg.get("source") != "app")
        ):
            return []
        # NOWEB отдаёт адрес личного диалога в from даже для ответа с телефона.
        destination = msg.get("to") if outgoing else None
        chat = _text(destination or msg.get("from"), 200)
        match = re.fullmatch(r"([0-9]{6,20})@(c\.us|s\.whatsapp\.net|lid)", chat)
        mid = _text(msg.get("id"), 200)
        text = _text(msg.get("body"))
        media = msg.get("hasMedia") is True
        if not match or not mid or not (text or media):
            return []
        try:
            at = datetime.fromtimestamp(int(msg["timestamp"]), UTC)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            return []
        lid = chat if match[2] == "lid" else ""
        phone = match[1] if match[2] != "lid" else ""
        raw = msg.get("_data")
        key = raw.get("key") if isinstance(raw, dict) else None
        if isinstance(key, dict):
            for field in ("remoteJid", "remoteJidAlt"):
                jid = key.get(field)
                if jid and re.fullmatch(r"[0-9]{6,20}@lid", str(jid)):
                    if lid and lid != jid:
                        return []
                    lid = jid
                    continue
                if not jid:
                    continue
                candidate = waha.identity({"id": jid})
                if not candidate or (phone and phone != candidate):
                    return []
                phone = candidate
        if phone:
            chat = phone + "@c.us"
        name = (
            _text(raw.get("pushName"), 120)
            if isinstance(raw, dict) and not outgoing
            else ""
        )
        return [Inbound(chat, mid, name, phone, text, at, media, outgoing, lid)]

    def send(self, chat_id, text):
        try:
            response = self.transport.send(self.account.external_id, chat_id, text)
        except ApiError as exc:
            # Нет гарантии, что при потере ответа сообщение не было доставлено.
            raise DeliveryError("waha_unconfirmed", False) from exc
        mid = _text(response.get("id"), 200)
        if not mid:
            raise DeliveryError("waha_unconfirmed", False)
        return mid


KITS: dict[str, type[ChannelKit]] = {
    kit.provider: kit for kit in (TelegramKit, WhatsAppKit, InstagramKit, WahaKit)
}


def kit_class(provider) -> type[ChannelKit]:
    kit = KITS.get(provider)
    if kit is None:
        raise ApiError(
            "Выберите канал: Telegram-бот, WhatsApp Business или Instagram Direct."
        )
    return kit


def kit_for(account: ChannelAccount, transport=None) -> ChannelKit:
    credentials = json.loads(decrypt(account.credentials))
    return kit_class(account.provider)(account, credentials, transport)


def seal(credentials: dict) -> str:
    return encrypt(json.dumps(credentials))
