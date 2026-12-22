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
        parser.add_argument("--request-id")
        parser.add_argument(
            "--no-charge",
            action="store_true",
            help="Документально подтверждено отсутствие записи в счёте",
        )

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
                    "profile",
                    "account",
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
                        row.profile,
                        row.account,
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
                or cost > 10**15
                or not evidence
                or not evidence.strip()
                or len(evidence) > 120
            ):
                raise CommandError(
                    "Нужны --attempt, --cost и --evidence (номер документа сверки)."
                )
            row = (
                UsageAttempt.objects.select_for_update()
                .filter(
                    pk=attempt,
                    ceiling__gt=0,
                    state__in=[
                        "unknown",
                        "excess",
                        "done",
                        "error",
                        "verified",
                        "no_charge",
                    ],
                )
                .first()
            )
            if not row:
                raise CommandError("Нет операции на сверке.")
            run = AssistantRun.objects.select_for_update().get(pk=row.run_id)
            if run.status not in ("done", "failed"):
                raise CommandError("Дождитесь завершения операции.")
            cfg = billing.control()
            request_id = (options.get("request_id") or row.request_id).strip()
            if options.get("no_charge"):
                if cost or options.get("request_id"):
                    raise CommandError(
                        "Для отсутствующей операции стоимость должна быть нулевой, без --request-id."
                    )
                request_id = ""
            if cost and not request_id:
                raise CommandError("Для подтверждённого расхода нужен --request-id.")
            if len(request_id) > 200 or (
                request_id
                and UsageAttempt.objects.filter(account=row.account)
                .exclude(pk=row.pk)
                .filter(request_id=request_id)
                .exists()
            ):
                raise CommandError("Проверьте уникальность идентификатора провайдера.")
            if any(x["evidence"] == evidence for x in row.corrections):
                raise CommandError("Документ уже использован в этой операции.")
            previous_unknown = row.state == "unknown"
            row.corrections.append(
                dict(
                    previous=row.cost,
                    previous_id=row.request_id,
                    state=row.state,
                    cost=cost,
                    request=request_id,
                    evidence=evidence,
                    at=timezone.now().isoformat(),
                )
            )
            row.request_id = request_id
            row.state = "verified" if request_id else "no_charge"
            row.evidence = evidence
            row.cost = cost
            row.resolved_at = timezone.now()
            row.save()
            closed = run.entries.exclude(kind="hold").exists()
            if not closed:
                credits.settle(run, run.status == "done")
            elif not run.usage.filter(
                state__in=["unknown", "pending", "excess"]
            ).exists():
                # Корректировка счёта провайдера не разрешает повторный дебет клиента.
                hold = run.entries.get(kind="hold")
                taken = -sum(run.entries.values_list("amount", flat=True))
                expected = billing.units(
                    run.pricing, sum(run.usage.values_list("cost", flat=True))
                )
                if taken > expected:
                    run.entries.create(
                        organization_id=run.organization_id,
                        reference=f"adjust:{row.pk}:{len(row.corrections)}",
                        kind="return",
                        period=hold.period,
                        agent=hold.agent,
                        amount=taken - expected,
                    )
            if previous_unknown and row.bounded and cost <= row.ceiling:
                return
            cfg.review_days = sorted(set(cfg.review_days + [row.day.isoformat()]))
            cfg.stopped = True
            cfg.save()
            if cost > row.ceiling:
                self.stdout.write(
                    "Превышен резерв. Проверьте тариф перед возобновлением."
                )
                action = "stop"
            else:
                return
        cfg = billing.control()
        if action == "resume" and cfg.review_days:
            raise CommandError("Сначала сверьте дни: " + ", ".join(cfg.review_days))
        if (
            action == "resume"
            and UsageAttempt.objects.filter(state__in=["unknown", "excess"]).exists()
        ):
            raise CommandError("Остались расходы на сверке.")
        cfg.stopped = action == "stop"
        cfg.save()
