"""Каналы компании (Facade): подключение, приём вебхуков и ответ клиенту.

Приём идемпотентен: сообщение с тем же идентификатором провайдера не
сохраняется дважды, поэтому повтор вебхука безопасен. Сообщения одного
канала принимаются под блокировкой канала: два первых сообщения из нового
чата не создадут две заявки.
"""

import json
import secrets
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crm.conversations import events
from crm.conversations.models import Conversation, Message
from crm.core.errors import ApiError
from crm.core.tokens import digest
from crm.core.validation import clean_text, require_version
from crm.intake.services import (
    Inquiry,
    default_branch,
    fallback_assignee,
    register,
)
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.models import Lead
from crm.sales.selectors import find_lead
from crm.sales.services import company_branch
from crm.sales.sources import active_sources, clean_source

from . import templates
from .models import ChannelAccount, ChannelDelivery
from .providers import Inbound, kit_class, kit_for, seal

MAX_REPLY = 4000
MAX_CHANNELS = 10


def webhook_url(account):
    # Без завершающего «/»: провайдеры не следуют перенаправлению.
    return f"{settings.FRONTEND_URL}/api/channels/{account.id}/webhook"


def company_channels(company_id):
    return ChannelAccount.objects.filter(organization_id=company_id).order_by(
        "-is_active", "created_at"
    )


@transaction.atomic
def connect_channel(actor, company_id, data):
    """Подключить канал; для каналов Meta возвращает токен проверки вебхука."""
    get_membership(actor, company_id, Perm.MANAGE_INTAKE, lock=True)
    if company_channels(company_id).filter(is_active=True).count() >= MAX_CHANNELS:
        raise ApiError(f"Не более {MAX_CHANNELS} каналов.")
    kit = kit_class(data.get("provider"))
    credentials = kit.clean_credentials(data)
    secret = secrets.token_urlsafe(32)
    if kit.subscription:
        credentials["verify_token"] = secret
    source = data.get("source")
    if source is None:
        source = kit.label if kit.label in _sources(company_id) else ""
    account = ChannelAccount(
        id=uuid.uuid4(),
        organization_id=company_id,
        provider=kit.provider,
        credentials=seal(credentials),
        webhook_secret_hash=digest(secret),
        source=clean_source(company_id, source),
        branch=company_branch(company_id, data["branch_id"])
        if data.get("branch_id")
        else default_branch(company_id),
        created_by=actor,
    )
    channel = kit(account, credentials)
    visible = channel.identify()
    # Дубль проверяется до подключения: иначе вебхук работающего канала
    # переключился бы на новую запись.
    if ChannelAccount.objects.filter(
        provider=account.provider, external_id=visible["external_id"], is_active=True
    ).exists():
        raise ApiError("Этот канал уже подключён в CRM.", 409)
    name = clean_text(
        data.get("name") or visible["name"] or kit.label, "Название канала", 120
    )
    # Тот же бот, отключённый раньше в этой компании, включается снова: старые
    # чаты продолжаются в своих диалогах, а не открывают новые заявки.
    previous = (
        ChannelAccount.objects.select_for_update()
        .filter(
            organization_id=company_id,
            provider=account.provider,
            external_id=visible["external_id"],
            is_active=False,
        )
        .order_by("-created_at")
        .first()
    )
    if previous:
        for field in ("credentials", "webhook_secret_hash", "source", "branch"):
            setattr(previous, field, getattr(account, field))
        previous.is_active, previous.last_error = True, ""
        previous.version += 1
        account = previous
    account.external_id, account.name = visible["external_id"], name
    # Сначала запись, потом вебхук: если сохранить не удастся, провайдер не
    # будет слать сообщения на несуществующий канал.
    account.save(force_insert=previous is None)
    kit(account, credentials).connect(webhook_url(account), secret)
    audit.record(company_id, actor, "channel.connected", account.id)
    return account, credentials.get("verify_token", "")


@transaction.atomic
def update_channel(actor, company_id, account_id, data):
    get_membership(actor, company_id, Perm.MANAGE_INTAKE, lock=True)
    account = (
        ChannelAccount.objects.select_for_update()
        .filter(organization_id=company_id, pk=account_id)
        .first()
    )
    if account is None:
        raise ApiError("Канал не найден.", 404)
    require_version(account, data, "Канал изменился. Обновите страницу.")
    if "name" in data:
        account.name = clean_text(data["name"], "Название канала", 120)
    if "source" in data:
        account.source = clean_source(company_id, data["source"])
    if "branch_id" in data:
        account.branch = company_branch(company_id, data["branch_id"])
    if "templates" in data:
        if not account.supports_templates:
            raise ApiError("Шаблоны сообщений есть только у WhatsApp.")
        account.templates = templates.clean_templates(data["templates"])
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise ApiError("Некорректное значение переключателя.")
        account.is_active = data["is_active"]
    account.version += 1
    account.save()
    audit.record(company_id, actor, "channel.updated", account.id)
    return account


def _sources(company_id):
    return set(active_sources(company_id).values_list("name", flat=True))


def active_account(account_id) -> ChannelAccount:
    account = ChannelAccount.objects.filter(pk=account_id, is_active=True).first()
    if account is None:
        raise ApiError("Канал не найден или отключён.", 404)
    return account


def verify_subscription(account, params):
    """Проверка вебхука Meta: кабинет присылает наш токен и ждёт challenge."""
    kit = kit_for(account)
    token = kit.credentials.get("verify_token", "")
    if params.get("hub.mode") != "subscribe" or not token:
        raise ApiError("Некорректная проверка вебхука.", 403)
    if not secrets.compare_digest(params.get("hub.verify_token", ""), token):
        raise ApiError("Некорректная проверка вебхука.", 403)
    return params.get("hub.challenge", "")


def receive_webhook(account, headers, body: bytes, transport=None) -> int:
    kit = kit_for(account, transport)
    if not kit.verify(headers, body):
        raise ApiError("Подпись вебхука не прошла проверку.", 403)
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise ApiError("Некорректный JSON вебхука.")
    return sum(accept(account, item) for item in kit.parse(payload))


@transaction.atomic
def accept(account, item: Inbound) -> bool:
    """Сохранить входящее сообщение; False — оно уже было принято."""
    account = ChannelAccount.objects.select_for_update().get(pk=account.pk)
    kit = kit_class(account.provider)
    conversation = (
        Conversation.objects.filter(account=account, external_id=item.chat_id)
        .select_related("lead")
        .first()
    )
    if conversation is None:
        conversation = _open_conversation(account, kit, item)
    message, created = Message.objects.get_or_create(
        conversation=conversation,
        fingerprint=digest(f"id:{item.external_id}"),
        defaults=dict(
            direction=Message.Direction.INCOMING,
            external_id=item.external_id,
            author=item.name,
            sent_at=item.sent_at,
            text=item.text,
            has_attachment=item.has_attachment,
        ),
    )
    account.last_event_at = timezone.now()
    account.last_error = ""
    account.save(update_fields=["last_event_at", "last_error"])
    if not created:
        return False
    lead = Lead.objects.select_for_update().get(pk=conversation.lead_id)
    lead.message_received(item.sent_at)
    lead.save(update_fields=["awaiting_reply_since", "updated_at"])
    conversation.save(update_fields=["updated_at"])
    events.message_received(lead, conversation)
    return True


def _open_conversation(account, kit, item):
    """Новый чат — новая заявка во «Входящих»; клиента ищет менеджер сам."""
    company_id = account.organization_id
    source = account.source if account.source in _sources(company_id) else ""
    branch = account.branch if account.branch.is_active else default_branch(company_id)
    inquiry = Inquiry(
        phone=item.phone,
        caller_name=item.name or f"Клиент из {kit.label}",
        title=f"Сообщение в {kit.label}",
        profile={"source": source},
    )
    lead = register(
        account.created_by,
        company_id,
        inquiry,
        branch=branch,
        fallback=fallback_assignee(company_id, account.created_by_id),
        note=f"Новый диалог в канале «{account.name}»",
        by_staff=False,
    )
    return Conversation.objects.create(
        organization_id=company_id,
        source=kit.source,
        account=account,
        external_id=item.chat_id,
        title=item.name or item.chat_id,
        lead=lead,
        tracking=False,
        created_by=None,
    )


@transaction.atomic
def reply(actor, company_id, conversation_id, data):
    """Ответ клиенту из карточки: сообщение сохраняется сразу, уходит очередью.

    Свободный текст — пока открыто окно ответа провайдера; шаблон WhatsApp
    можно отправить в любое время.
    """
    member = get_membership(actor, company_id)
    conversation = (
        Conversation.objects.select_related("account")
        .filter(organization_id=company_id, pk=conversation_id)
        .first()
    )
    if conversation is None:
        raise ApiError("Диалог не найден.", 404)
    lead = find_lead(member, conversation.lead_id, lock=True)
    account = conversation.account
    if account is None:
        raise ApiError("Это переписка из расширения: ответьте в мессенджере.", 409)
    if not account.is_active:
        raise ApiError("Канал отключён в настройках компании.", 409)
    template, text = _reply_content(account, conversation, data)
    now = timezone.now()
    message = Message.objects.create(
        conversation=conversation,
        direction=Message.Direction.OUTGOING,
        author=actor.name,
        sent_at=now,
        text=text,
        fingerprint=digest(f"out:{uuid.uuid4()}"),
    )
    ChannelDelivery.objects.create(message=message, account=account, template=template)
    lead.replied(now)
    lead.save(update_fields=["awaiting_reply_since", "first_response_at", "updated_at"])
    conversation.save(update_fields=["updated_at"])
    return message


def _reply_content(account, conversation, data):
    """(шаблон или None, текст сообщения в переписке)."""
    if data.get("template") is not None:
        if not account.supports_templates:
            raise ApiError("Шаблоны сообщений есть только у WhatsApp.")
        return templates.fill(account.templates, data["template"])
    kit = kit_class(account.provider)
    text = clean_text(data.get("text"), "Сообщение", MAX_REPLY)
    kit.check_text(text)
    last_inbound = (
        conversation.messages.filter(direction=Message.Direction.INCOMING)
        .order_by("-sent_at")
        .values_list("sent_at", flat=True)
        .first()
    )
    if not account.reply_window_open(last_inbound):
        raise ApiError(kit.closed_window, 409)
    return None, text
