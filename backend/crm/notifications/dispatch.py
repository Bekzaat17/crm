"""Исполнитель очереди сообщений."""

from django.utils import timezone

from crm.core.crypto import decrypt
from crm.core.errors import ApiError
from crm.core.outbox import Queue

from .channels import Content, DeliveryError, channel_for
from .models import OutboundMessage

Status = OutboundMessage.Status


class MessageQueue(Queue):
    model = OutboundMessage
    max_attempts = 8
    lease_seconds = 300

    def on_close(self, job, status):
        if status == Status.SENT:
            job.sent_at = timezone.now()
        # Содержимое может включать действующие ссылки: после завершения не храним.
        job.subject = ""
        job.body = ""


queue = MessageQueue()
claim_next = queue.claim


def dispatch_one(channels=None):
    job = queue.claim()
    if job is None:
        return False
    try:
        content = Content(decrypt(job.subject), decrypt(job.body), job.url)
        channel_for(job.channel, channels).send(job, content)
    except DeliveryError as exc:
        queue.fail(job, exc.code, exc.retryable, exc.retry_after)
    except ApiError:
        queue.fail(job, "configuration", retryable=True)
    else:
        queue.finish(job, Status.SENT)
    return True


def dispatch_all(channels=None, limit=1000):
    """Отправить всё готовое (тесты и разовый запуск)."""
    count = 0
    while count < limit and dispatch_one(channels):
        count += 1
    return count
