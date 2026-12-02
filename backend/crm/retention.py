"""Очистка устаревших записей очередей и служебных счётчиков.

Правило — выборка записей, которые больше не нужны после срока хранения:
отправленные сообщения очереди, старые уведомления в CRM, обработанные
события, отметки напоминаний, счётчики лимитов, истёкшие ключи и сессии.
Не удаляется ничего, на чём держится однократность: запуски сценариев,
передачи в RehubPro, импорт переписки, журнал действий.

Удаление идёт пачками, чтобы не держать долгие блокировки. Запускается раз
в сутки из `run_worker` и вручную командой `purge_expired`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.sessions.models import Session
from django.db.models import QuerySet
from django.utils import timezone

from crm.core.models import RateLimitBucket
from crm.events.models import DomainEvent, EventDelivery
from crm.notifications.models import (
    Notification,
    OutboundMessage,
    ReminderDispatch,
    TelegramLinkToken,
)
from crm.notifications.reminders import WINDOW

BATCH = 1000
Finished = OutboundMessage.Status
Waiting = EventDelivery.Status


@dataclass(frozen=True)
class Rule:
    name: str
    keep: timedelta
    # Граница хранения → записи старше неё, которые можно удалить.
    records: Callable[[datetime], QuerySet]


RULES: tuple[Rule, ...] = (
    Rule(
        "Отправленные сообщения очереди",
        timedelta(days=30),
        lambda cutoff: OutboundMessage.objects.filter(
            status__in=[Finished.SENT, Finished.FAILED], created_at__lt=cutoff
        ),
    ),
    Rule(
        "Уведомления в CRM",
        timedelta(days=90),
        lambda cutoff: Notification.objects.filter(created_at__lt=cutoff),
    ),
    Rule(
        "Обработанные события",
        timedelta(days=30),
        lambda cutoff: DomainEvent.objects.filter(occurred_at__lt=cutoff).exclude(
            deliveries__status__in=[Waiting.PENDING, Waiting.SENDING, Waiting.RETRY]
        ),
    ),
    # Напоминания смотрят назад только на WINDOW: старые отметки не нужны.
    Rule(
        "Отметки напоминаний",
        WINDOW + timedelta(days=1),
        lambda cutoff: ReminderDispatch.objects.filter(due_at__lt=cutoff),
    ),
    Rule(
        "Счётчики лимитов",
        timedelta(days=1),
        lambda cutoff: RateLimitBucket.objects.filter(started_at__lt=cutoff),
    ),
    Rule(
        "Ключи привязки Telegram",
        timedelta(days=1),
        lambda cutoff: TelegramLinkToken.objects.filter(expires_at__lt=cutoff),
    ),
    Rule(
        "Истёкшие сессии",
        timedelta(0),
        lambda cutoff: Session.objects.filter(expire_date__lt=cutoff),
    ),
)


def _delete_in_batches(queryset):
    deleted = 0
    while ids := list(queryset.values_list("pk", flat=True)[:BATCH]):
        queryset.model.objects.filter(pk__in=ids).delete()
        deleted += len(ids)
    return deleted


def purge(now=None, rules=RULES) -> dict[str, int]:
    """Удалить устаревшие записи; вернуть, сколько удалено по каждому правилу."""
    now = now or timezone.now()
    return {
        rule.name: _delete_in_batches(rule.records(now - rule.keep)) for rule in rules
    }
