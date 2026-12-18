"""«Входящие» и подсказка совпадений по телефону."""

from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from crm.core.phones import phone_digits
from crm.sales.models import Client, PipelineStage
from crm.sales.selectors import clients_for, leads_for
from crm.sales.serializers import LEAD_RELATED

MIN_LOOKUP_DIGITS = 6
MAX_MATCHES = 10


def inbox(member):
    """Включая повторные обращения из архива: новая заявка без
    первого ответа или сообщение в мессенджере без ответа. Срочные выше,
    затем дольше всех ждущие."""
    waiting = Q(
        first_response_at__isnull=True, stage__kind=PipelineStage.Kind.OPEN
    ) | Q(awaiting_reply_since__isnull=False)
    return (
        leads_for(member)
        .filter(waiting)
        .exclude(deferred_until__gt=timezone.now())
        .annotate(waiting_since=Coalesce("awaiting_reply_since", "created_at"))
        .select_related(*LEAD_RELATED)
        .order_by("-urgent", "waiting_since", "id")
    )


def phone_matches(member, raw_phone):
    """Карточки с таким номером у клиента или родственника.

    Сотрудник видит только доступные ему карточки; о недоступных сообщается
    лишь их количество — без имён, чтобы не раскрыть чужих клиентов.
    """
    digits = phone_digits(raw_phone)
    if len(digits) < MIN_LOOKUP_DIGITS:
        return [], 0
    match = Q(phone_digits=digits) | Q(contacts__phone_digits=digits)
    company = Client.objects.filter(organization_id=member.organization_id)
    matching_ids = set(company.filter(match).values_list("pk", flat=True))
    accessible = clients_for(member).filter(pk__in=matching_ids)
    visible = list(
        accessible.prefetch_related("contacts").order_by("-created_at")[:MAX_MATCHES]
    )
    return visible, len(matching_ids) - accessible.count()
