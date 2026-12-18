from datetime import timedelta
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from crm.assistant.models import AssistantRun
from crm.conversations.models import Message
from crm.sales.models import Lead, LeadActivity


class Command(BaseCommand):
    help = "Обезличить тексты закрытых обращений, сохранив идентификаторы, финансовый журнал и историю действий. По умолчанию только подсчёт."

    def add_arguments(self, parser):
        parser.add_argument("org", type=UUID)
        parser.add_argument("days", type=int)
        parser.add_argument("--apply", action="store_true")

    def handle(self, org, days, apply, **options):
        if not 1 <= days <= 36500:
            raise CommandError("Укажите срок хранения в днях.")
        cutoff = timezone.now() - timedelta(days=days)
        closed = Lead.objects.filter(
            organization_id=org,
            stage__kind__in=["refused", "admitted"],
            updated_at__lt=cutoff,
            awaiting_reply_since=None,
        )
        runs = AssistantRun.objects.filter(
            organization_id=org,
            lead__in=closed,
            status__in=["done", "failed"],
            finished_at__lt=cutoff,
        ).exclude(result={})
        activities = LeadActivity.objects.filter(
            lead__in=closed, kind__in=["transcript", "assistant"], created_at__lt=cutoff
        ).exclude(text="[Удалено по сроку хранения]")
        messages = (
            Message.objects.filter(
                conversation__organization_id=org,
                conversation__lead__in=closed,
                created_at__lt=cutoff,
            )
            .exclude(delivery__status__in=["pending", "sending", "retry", "unknown"])
            .exclude(text="", author="")
        )
        for label, rows, changes in [
            ("Результаты ИИ", runs, dict(result={}, audio_name="", audio="")),
            ("История ИИ", activities, dict(text="[Удалено по сроку хранения]")),
            ("Сообщения", messages, dict(text="", author="")),
        ]:
            count = rows.count()
            if apply:
                count = 0
                while True:
                    with transaction.atomic():
                        ids = list(
                            rows.order_by("pk").values_list("pk", flat=True)[:500]
                        )
                        if not ids:
                            break
                        count += rows.filter(pk__in=ids).update(**changes)
            self.stdout.write(f"{label}: {count}")
