"""Отправка ответов клиентам через очередь `core/outbox`.

Провайдер вызывается вне транзакции, результат пишется под действующей
арендой. Отключённый канал и окончательные ошибки (бот заблокирован,
неверный ключ) завершают отправку без повторов. Если ответ так и не ушёл,
клиент снова отмечается как ждущий ответа и возвращается во «Входящие».
"""

from django.db import transaction
from django.utils import timezone

from crm.conversations.models import Message
from crm.core.errors import ApiError
from crm.core.outbox import Queue
from crm.sales.followup import can_reply_to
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
        elif status in (Status.FAILED, Status.UNKNOWN) and not job.automatic_for_id:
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
    lead.save(update_fields=["awaiting_reply_since", "deferred_until", "updated_at"])


@transaction.atomic
def _sent(job, external_id):
    current = queue.current(job)
    if current is None:
        return
    current.message.external_id = external_id[:200]
    current.message.save(update_fields=["external_id"])
    queue.close(current, Status.SENT)


@transaction.atomic
def send_waha(job, transport):
    from .greeting import still_current
    from .pairing import locked

    job.account = locked(job.account)
    job.message.refresh_from_db()
    chat = job.message.conversation
    if (
        not job.account.is_active
        or chat.account_id != job.account_id
        or not can_reply_to(chat.lead, chat)
    ):
        raise ApiError("Получатель изменился.", 409)
    if job.automatic_for_id and not still_current(job):
        raise ApiError("Автоответ отменён.", 409)
    return kit_for(job.account, transport).send(chat.external_id, job.message.text)


def deliver_one(transport=None) -> bool:
    job = queue.claim()
    if job is None:
        return False
    account = job.account
    if job.dispatch_started:
        queue.finish(job, Status.UNKNOWN, "waha_unconfirmed")
        return True
    if not account.is_active:
        queue.fail(job, "channel_disabled", retryable=False)
        return True
    message = job.message
    if not can_reply_to(message.conversation.lead, message.conversation):
        queue.fail(job, "contact_restricted", retryable=False)
        return True
    chat_id = message.conversation.external_id
    if account.provider == "waha":
        # Маркер фиксируется до сетевого вызова, в отдельной транзакции.
        marked = ChannelDelivery.objects.filter(
            pk=job.pk, lease_id=job.lease_id, dispatch_started=None
        ).update(dispatch_started=timezone.now())
        if not marked:
            return True
        try:
            external_id = send_waha(job, transport)
        except DeliveryError:
            queue.finish(job, Status.UNKNOWN, "waha_unconfirmed")
        except ApiError:
            queue.fail(job, "cancelled", False)
        else:
            _sent(job, external_id)
        return True
    try:
        kit = kit_for(account, transport)
        external_id = (
            kit.send_template(chat_id, job.template)
            if job.template
            else kit.send(chat_id, message.text)
        )
    except ApiError:
        queue.fail(job, "channel_configuration", retryable=False)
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
