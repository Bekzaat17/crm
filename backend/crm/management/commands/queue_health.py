import json

from django.core.management.base import BaseCommand
from django.db.models import Min
from django.utils import timezone

from crm.assistant import billing
from crm.assistant.models import AssistantRun, UsageAttempt
from crm.channels.models import ChannelAccount, ChannelDelivery
from crm.core.outbox import eligible
from crm.events.models import EventDelivery
from crm.integrations.models import AdmissionTransfer
from crm.notifications.models import OutboundMessage


class Command(BaseCommand):
    help = "Задержка и ошибки очередей без номеров и данных клиентов"

    def handle(self, **options):
        now = timezone.now()
        result = {}
        for model in (
            AssistantRun,
            ChannelDelivery,
            AdmissionTransfer,
            EventDelivery,
            OutboundMessage,
        ):
            ready = model.objects.filter(eligible(now))
            oldest = ready.aggregate(value=Min("next_attempt_at"))["value"]
            result[model.__name__] = dict(
                ready=ready.count(),
                oldest_seconds=max(0, int((now - oldest).total_seconds()))
                if oldest
                else 0,
                expired=model.objects.filter(
                    status="sending", lease_until__lte=now
                ).count(),
                unknown=model.objects.filter(status="unknown").count(),
            )
        slots = ChannelAccount.objects.filter(waha_slot__isnull=False)
        result["waha"] = dict(
            reserved=slots.count(),
            inactive=slots.filter(is_active=False).count(),
            recovering=slots.filter(recovery__end__isnull=False).count(),
            errors=slots.filter(recovery__error__isnull=False).count(),
            manual=slots.filter(recovery__review__isnull=False).count(),
            unchecked=slots.filter(recovery__through__isnull=True).count(),
            oldest_seconds=max(
                (
                    int(now.timestamp()) - s["through"]
                    for s in slots.values_list("recovery", flat=True)
                    if s.get("through")
                ),
                default=0,
            ),
        )
        result["ai"] = dict(
            stopped=billing.globally_stopped(),
            unresolved=UsageAttempt.objects.filter(
                state__in=["unknown", "excess"]
            ).count(),
        )
        self.stdout.write(json.dumps(result))
