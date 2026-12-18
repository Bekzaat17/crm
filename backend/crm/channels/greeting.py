"""Один нейтральный ответ на точное приветствие. Любой другой текст остаётся менеджеру."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crm.assistant.services import availability
from crm.conversations.models import Message
from crm.core.errors import ApiError
from crm.core.tokens import digest
from crm.organizations import audit
from crm.sales.followup import can_reply_to

from .models import ChannelAccount, ChannelDelivery

RU = "Здравствуйте! Это автоматический ответ. Ваше сообщение получено. Менеджер ответит в этом чате."
KK = "Сәлеметсіз бе! Бұл автоматты жауап. Хабарламаңыз алынды. Менеджер осы чатта жауап береді."
GREETINGS = {
    **dict.fromkeys(
        ("здравствуйте", "добрый день", "добрый вечер", "привет", "доброе утро"), RU
    ),
    **dict.fromkeys(("сәлем", "сәлеметсіз бе", "сәлеметсіздер ме", "қайырлы күн"), KK),
}


def enabled(account):
    try:
        a = availability(account.organization_id)
        return a.settings.features.get("auto", False) and a.permitted("auto")
    except ApiError:
        return False


@transaction.atomic
def toggle(account, actor, value):
    current = ChannelAccount.objects.select_for_update().get(pk=account.pk)
    if type(value) is not bool or (
        value and (not current.is_active or not enabled(current))
    ):
        raise ApiError(
            "Сначала разрешите автоответы в настройках ИИ и подключите номер.", 409
        )
    current.auto_reply = value
    current.save(update_fields=["auto_reply"])
    audit.record(current.organization_id, actor, "channel.updated", current.pk)
    return value


def safe(account, chat, lead, incoming):
    return (
        account.auto_reply
        and enabled(account)
        and not chat.auto_paused
        and not lead.urgent
        and lead.stage.kind == "open"
        and can_reply_to(lead, chat)
        and not incoming.has_attachment
        and incoming.sent_at
        and timezone.now() - timedelta(minutes=3)
        <= incoming.sent_at
        <= timezone.now() + timedelta(seconds=30)
    )


def schedule(account, chat, lead, incoming):
    reply = GREETINGS.get(incoming.text.strip().casefold().rstrip("!. "))
    if (
        not reply
        or not safe(account, chat, lead, incoming)
        or chat.messages.exclude(pk=incoming.pk).exists()
    ):
        return
    if (
        ChannelDelivery.objects.filter(
            account=account,
            automatic_for__isnull=False,
            message__created_at__date=timezone.localdate(),
        ).count()
        >= 100
    ):
        return
    msg = Message.objects.create(
        conversation=chat,
        direction="out",
        author="Автоответ",
        text=reply,
        sent_at=timezone.now(),
        fingerprint=digest("auto:" + str(incoming.pk)),
    )
    ChannelDelivery.objects.create(
        account=account,
        message=msg,
        automatic_for=incoming,
        next_attempt_at=timezone.now() + timedelta(seconds=15),
    )


def still_current(job):
    chat = job.message.conversation
    incoming = job.automatic_for
    return (
        incoming.conversation_id == chat.pk
        and safe(job.account, chat, chat.lead, incoming)
        and not chat.messages.exclude(pk__in=[job.message_id, incoming.pk]).exists()
    )
