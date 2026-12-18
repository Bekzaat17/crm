"""Итог звонка по обращению.

Звонки идут с мобильных телефонов, поэтому итог отмечает менеджер одним
нажатием. Политика исхода задаёт следующий контакт, если менеджер не указал
время сам: «не ответили» — перезвонить через 30 минут, «занято» — через 15,
«дозвонились» — прежний запланированный контакт выполнен.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.db import models, transaction
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.validation import optional, optional_aware_datetime
from crm.organizations.context import get_membership

from . import events
from .models import LeadActivity
from .selectors import find_lead


class Outcome(models.TextChoices):
    REACHED = "reached", "Дозвонились"
    NO_ANSWER = "no_answer", "Не ответили"
    BUSY = "busy", "Занято"
    WRONG_NUMBER = "wrong_number", "Неверный номер"


@dataclass(frozen=True)
class OutcomePolicy:
    outcome: Outcome
    callback_after: timedelta | None = None
    completes_contact: bool = False

    def next_contact(self, now, requested, current):
        """Время следующего контакта после звонка с этим исходом."""
        if requested is not None:
            return requested
        if self.callback_after is not None:
            return now + self.callback_after
        return None if self.completes_contact else current


POLICIES = {
    policy.outcome: policy
    for policy in (
        OutcomePolicy(Outcome.REACHED, completes_contact=True),
        OutcomePolicy(Outcome.NO_ANSWER, timedelta(minutes=30)),
        OutcomePolicy(Outcome.BUSY, timedelta(minutes=15)),
        OutcomePolicy(Outcome.WRONG_NUMBER),
    )
}


def _policy(value):
    try:
        return POLICIES[Outcome(value)]
    except ValueError:
        raise ApiError("Выберите итог звонка.")


@transaction.atomic
def log_call(actor, company_id, lead_id, data):
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id, lock=True)
    if lead.contact_target == "none" or (
        lead.contact_target == "caller" and not lead.caller_id
    ):
        raise ApiError("Проверьте разрешение на связь в карточке.", 409)
    lead.deferred_until = None
    policy = _policy(data.get("outcome"))
    note = optional(data, "note", 1000, "Комментарий к звонку")
    requested = optional_aware_datetime(
        data.get("next_contact_at"), "Укажите время следующего звонка с часовым поясом."
    )
    now = timezone.now()
    lead.next_contact_at = policy.next_contact(now, requested, lead.next_contact_at)
    # Дозвонились — клиент получил ответ, в том числе на сообщение в мессенджере.
    if policy.outcome == Outcome.REACHED:
        lead.replied(now)
    else:
        lead.mark_responded(now)
    lead.version += 1
    lead.save()
    text = f"Звонок: {policy.outcome.label.lower()}"
    if note:
        text += f". {note}"
    LeadActivity.objects.create(lead=lead, actor=actor, kind="call", text=text)
    events.lead_contacted(lead, actor, policy.outcome)
    return lead
