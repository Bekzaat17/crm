"""Рабочие очереди и ограничения обратной связи."""

from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.phones import phone_digits


def apply_queue(lead, data, company_branch):
    mode = data.get("queue")
    if lead.stage.kind != "open":
        if lead.deferred_until:
            lead.next_contact_at = None
        lead.deferred_until = None
        lead.waiting_branch = None
        return []
    if mode is None:
        if (
            lead.deferred_until
            and lead.deferred_until > timezone.now()
            and "next_contact_at" in data
        ):
            lead.deferred_until = lead.next_contact_at
        return []
    if mode not in ("open", "waiting", "deferred"):
        raise ApiError("Неизвестный список обращений.")
    before = (lead.waiting_branch_id, lead.deferred_until)
    if mode == "deferred":
        if not lead.next_contact_at or lead.next_contact_at <= timezone.now():
            raise ApiError("Для возврата в работу укажите будущее время.")
        if lead.awaiting_reply_since:
            raise ApiError("Сначала ответьте на входящее сообщение.", 409)
        lead.deferred_until = lead.next_contact_at
    else:
        if (
            lead.deferred_until
            and lead.deferred_until > timezone.now()
            and lead.deferred_until == lead.next_contact_at
        ):
            lead.next_contact_at = None
        lead.deferred_until = None
    lead.waiting_branch = (
        company_branch(lead.organization_id, data.get("waiting_branch_id"))
        if mode == "waiting"
        else None
    )
    if before == (lead.waiting_branch_id, lead.deferred_until):
        return []
    if lead.waiting_branch_id:
        return [f"Ожидает места: {lead.waiting_branch.name}"]
    if lead.deferred_until:
        return [f"Отложено до {timezone.localtime(lead.deferred_until):%d.%m.%Y %H:%M}"]
    return ["Возвращено в работу"]


def can_reply_to(lead, conversation):
    if not lead.contact_target:
        return True
    if lead.contact_target == "none":
        return False
    # Telegram и Instagram не подтверждают номер адресата.
    if conversation.source != "whatsapp":
        return False
    if conversation.external_id.endswith("@lid"):
        return False
    person = lead.caller if lead.contact_target == "caller" else lead.client
    return bool(
        person
        and person.phone_digits
        and person.phone_digits == phone_digits(conversation.external_id)
    )
