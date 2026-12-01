"""Исполнитель доставок событий.

Обработчик и отметка «обработано» выполняются в одной транзакции под
действующей арендой: изменения подписчика в БД применяются ровно один раз,
а при ошибке откатываются вместе с ней. В журнал пишется только тип ошибки —
текст исключения может содержать данные клиента.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crm.core import outbox

from .models import EventDelivery
from .registry import Registry, registry

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
LEASE_SECONDS = 120
Status = EventDelivery.Status


def _close(job, status, error=""):
    job.status = status
    job.last_error = error
    outbox.release(job)
    if status == Status.DONE:
        job.done_at = timezone.now()
    job.save()


@transaction.atomic
def claim_next():
    now = timezone.now()
    while True:
        job = outbox.lock_next(EventDelivery.objects, now)
        if job is None:
            return None
        if job.attempts < MAX_ATTEMPTS:
            break
        _close(job, Status.FAILED, "attempts_exhausted")
    outbox.take_lease(job, LEASE_SECONDS, now)
    job.attempts += 1
    job.save()
    return job


@transaction.atomic
def _retry_later(job, error):
    current = outbox.current_lease(EventDelivery.objects, job)
    if current is None:
        return
    if current.attempts >= MAX_ATTEMPTS:
        _close(current, Status.FAILED, error)
        return
    current.status = Status.RETRY
    current.last_error = error
    outbox.release(current)
    delay = outbox.backoff_seconds(current.attempts)
    current.next_attempt_at = timezone.now() + timedelta(seconds=delay)
    current.save()


def _handle(job, subscriptions: Registry):
    subscription = subscriptions.get(job.subscriber)
    with transaction.atomic():
        current = outbox.current_lease(EventDelivery.objects, job)
        if current is None:
            return  # аренду забрал другой исполнитель
        if subscription is None:
            _close(current, Status.FAILED, "unknown_subscriber")
            return
        subscription.handler(current.event)
        _close(current, Status.DONE)


def process_one(subscriptions: Registry = registry) -> bool:
    job = claim_next()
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
        _retry_later(job, error)
    return True


def process_all(subscriptions: Registry = registry, limit=1000) -> int:
    """Обработать всё готовое (тесты и разовый запуск)."""
    count = 0
    while count < limit and process_one(subscriptions):
        count += 1
    return count
