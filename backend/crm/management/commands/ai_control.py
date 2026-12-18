import csv
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from crm.assistant import billing, credits
from crm.assistant.models import AssistantRun, UsageAttempt


class Command(BaseCommand):
    help = "Остановка платных запросов, выгрузка для сверки и подтверждение расходов в миллионных долях тенге"

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["stop", "resume", "export", "resolve"])
        parser.add_argument("--attempt", type=int)
        parser.add_argument("--cost", type=int)
        parser.add_argument("--evidence")

    @transaction.atomic
    def handle(self, action, attempt, cost, evidence, **options):
        if action == "export":
            out = csv.writer(sys.stdout)
            out.writerow(
                [
                    "attempt",
                    "org",
                    "operation",
                    "day",
                    "stage",
                    "model",
                    "request",
                    "input",
                    "cached",
                    "output",
                    "seconds",
                    "state",
                    "reserve",
                    "cost",
                    "evidence",
                ]
            )
            for row in (
                UsageAttempt.objects.select_related("run").order_by("pk").iterator()
            ):
                out.writerow(
                    [
                        row.pk,
                        row.run.organization_id,
                        row.run_id,
                        row.day,
                        row.stage,
                        row.model,
                        row.request_id,
                        row.input_tokens,
                        row.cached_tokens,
                        row.output_tokens,
                        row.seconds,
                        row.state,
                        row.ceiling,
                        row.cost,
                        row.evidence,
                    ]
                )
            return
        if action == "resolve":
            if (
                not attempt
                or cost is None
                or cost < 0
                or not evidence
                or len(evidence) > 120
            ):
                raise CommandError(
                    "Нужны --attempt, --cost и --evidence (номер документа сверки)."
                )
            row = (
                UsageAttempt.objects.select_for_update()
                .filter(pk=attempt, state__in=["unknown", "excess"])
                .first()
            )
            if not row:
                raise CommandError("Нет операции на сверке.")
            run = AssistantRun.objects.select_for_update().get(pk=row.run_id)
            if run.status not in ("done", "failed"):
                raise CommandError("Дождитесь завершения операции.")
            row.state = "verified"
            row.evidence = evidence
            row.cost = cost
            row.resolved_at = timezone.now()
            row.save()
            credits.settle(run, run.status == "done")
            if cost > row.ceiling:
                self.stdout.write(
                    "Превышен резерв. Проверьте тариф перед возобновлением."
                )
                action = "stop"
            else:
                return
        cfg = billing.control()
        if (
            action == "resume"
            and UsageAttempt.objects.filter(state__in=["unknown", "excess"]).exists()
        ):
            raise CommandError("Остались расходы на сверке.")
        cfg.stopped = action == "stop"
        cfg.save()
