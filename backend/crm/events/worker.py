"""Исполнитель доставок событий.

Обработчик и отметка «обработано» выполняются в одной транзакции под
действующей арендой: изменения подписчика в БД применяются ровно один раз,
а при ошибке откатываются вместе с ней. В журнал пишется только тип ошибки —
текст исключения может содержать данные клиента.
"""

import logging

from django.db import transaction
from django.utils import timezone

from crm.core.outbox import Queue

from .models import EventDelivery
from .registry import Registry, registry

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
Status = EventDelivery.Status


class EventQueue(Queue):
    model = EventDelivery
    max_attempts = MAX_ATTEMPTS
    lease_seconds = 120

    def on_close(self, job, status):
        if status == Status.DONE:
            job.done_at = timezone.now()


queue = EventQueue()


def _handle(job, subscriptions: Registry):
    subscription = subscriptions.get(job.subscriber)
    with transaction.atomic():
        current = queue.current(job)
        if current is None:
            return  # аренду забрал другой исполнитель
        if subscription is None:
            queue.close(current, Status.FAILED, "unknown_subscriber")
            return
        subscription.handler(current.event)
        queue.close(current, Status.DONE)


def process_one(subscriptions: Registry = registry) -> bool:
    job = queue.claim()
    if job is None:
        return False
    try:
        _handle(job, subscriptions)
    except Exception as exc:  # подписчик не должен останавливать исполнителя
        error = type(exc).__name__[:120]
        logger.warning(
            "Событие %s не обработано подписчиком %s: %s",
            job.event_id,
            job.subscriber,
            error,
        )
        queue.fail(job, error, retryable=True)
    return True


def process_all(subscriptions: Registry = registry, limit=1000) -> int:
    """Обработать всё готовое (тесты и разовый запуск)."""
    count = 0
    while count < limit and process_one(subscriptions):
        count += 1
    return count
