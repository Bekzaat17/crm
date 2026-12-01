"""Отправка ответов клиентам через очередь `core/outbox`.

Провайдер вызывается вне транзакции, результат пишется под действующей
арендой. Отключённый канал и окончательные ошибки (бот заблокирован,
неверный ключ) завершают отправку без повторов.
"""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crm.core import outbox

from .models import ChannelDelivery
from .providers import DeliveryError, kit_for

MAX_ATTEMPTS = 6
LEASE_SECONDS = 120
Status = ChannelDelivery.Status


@transaction.atomic
def claim_next():
    now = timezone.now()
    while True:
        job = outbox.lock_next(ChannelDelivery.objects, now)
        if job is None:
            return None
        if job.attempts < MAX_ATTEMPTS:
            break
        _close(job, Status.FAILED, "attempts_exhausted")
    outbox.take_lease(job, LEASE_SECONDS, now)
    job.attempts += 1
    job.save()
    return job


def _close(job, status, error=""):
    job.status = status
    job.last_error = error
    outbox.release(job)
    job.save()


@transaction.atomic
def _finish(job, status, error="", external_id="", retry_after=0):
    current = outbox.current_lease(ChannelDelivery.objects, job)
    if current is None:
        return
    if status == Status.RETRY and current.attempts >= MAX_ATTEMPTS:
        status = Status.FAILED
    if status == Status.SENT:
        current.sent_at = timezone.now()
        current.message.external_id = external_id[:200]
        current.message.save(update_fields=["external_id"])
    if status == Status.RETRY:
        current.status, current.last_error = status, error
        outbox.release(current)
        delay = outbox.backoff_seconds(current.attempts, retry_after)
        current.next_attempt_at = timezone.now() + timedelta(seconds=delay)
        current.save()
        return
    _close(current, status, error)


def deliver_one(transport=None) -> bool:
    job = claim_next()
    if job is None:
        return False
    account = job.account
    if not account.is_active:
        _finish(job, Status.FAILED, "channel_disabled")
        return True
    message = job.message
    try:
        external_id = kit_for(account, transport).send(
            message.conversation.external_id, message.text
        )
    except DeliveryError as exc:
        status = Status.RETRY if exc.retryable else Status.FAILED
        _finish(job, status, exc.code, retry_after=exc.retry_after)
    else:
        _finish(job, Status.SENT, external_id=external_id)
    return True


def deliver_all(transport=None, limit=100) -> int:
    count = 0
    while count < limit and deliver_one(transport):
        count += 1
    return count
