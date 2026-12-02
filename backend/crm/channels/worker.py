"""Отправка ответов клиентам через очередь `core/outbox`.

Провайдер вызывается вне транзакции, результат пишется под действующей
арендой. Отключённый канал и окончательные ошибки (бот заблокирован,
неверный ключ) завершают отправку без повторов. Если ответ так и не ушёл,
клиент снова отмечается как ждущий ответа и возвращается во «Входящие».
"""

from django.db import transaction
from django.utils import timezone

from crm.conversations.models import Message
from crm.core.outbox import Queue
from crm.sales.models import Lead

from .models import ChannelDelivery
from .providers import DeliveryError, kit_for

Status = ChannelDelivery.Status


class DeliveryQueue(Queue):
    model = ChannelDelivery
    max_attempts = 6
    lease_seconds = 120

    def on_close(self, job, status):
        if status == Status.SENT:
            job.sent_at = timezone.now()
        elif status == Status.FAILED:
            _still_waiting(job.message)


queue = DeliveryQueue()


def _still_waiting(message):
    """Ответ не доставлен: клиент ждёт с момента своего последнего сообщения."""
    conversation = message.conversation
    last_inbound = (
        conversation.messages.filter(direction=Message.Direction.INCOMING)
        .order_by("-sent_at")
        .values_list("sent_at", flat=True)
        .first()
    )
    lead = Lead.objects.select_for_update().get(pk=conversation.lead_id)
    lead.message_received(last_inbound or message.sent_at)
    lead.save(update_fields=["awaiting_reply_since", "updated_at"])


@transaction.atomic
def _sent(job, external_id):
    current = queue.current(job)
    if current is None:
        return
    current.message.external_id = external_id[:200]
    current.message.save(update_fields=["external_id"])
    queue.close(current, Status.SENT)


def deliver_one(transport=None) -> bool:
    job = queue.claim()
    if job is None:
        return False
    account = job.account
    if not account.is_active:
        queue.fail(job, "channel_disabled", retryable=False)
        return True
    message = job.message
    kit = kit_for(account, transport)
    chat_id = message.conversation.external_id
    try:
        external_id = (
            kit.send_template(chat_id, job.template)
            if job.template
            else kit.send(chat_id, message.text)
        )
    except DeliveryError as exc:
        queue.fail(job, exc.code, exc.retryable, exc.retry_after)
    else:
        _sent(job, external_id)
    return True


def deliver_all(transport=None, limit=100) -> int:
    count = 0
    while count < limit and deliver_one(transport):
        count += 1
    return count
