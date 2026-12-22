"""Сверка полной выгрузки платных запросов за закрытый день Алматы."""

import csv
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from crm.assistant.billing import control
from crm.assistant.models import UsageAttempt


class Command(BaseCommand):
    help = "Сопоставить CSV account,request,cost или request,cost (микротенге) с попытками за день. Расхождение остановит новые вызовы."

    def add_arguments(self, parser):
        parser.add_argument("day", type=date.fromisoformat)
        parser.add_argument("source")

    def handle(self, day, source, **options):
        if day >= timezone.localdate():
            raise CommandError("Выберите завершившийся день.")
        actual = {}
        try:
            with open(source, encoding="utf-8-sig", newline="") as f:
                rows = csv.DictReader(f, strict=True)
                if rows.fieldnames not in (
                    ["request", "cost"],
                    ["account", "request", "cost"],
                ):
                    raise ValueError
                for item in rows:
                    key = (
                        item.get("account", "legacy").strip(),
                        item["request"].strip(),
                    )
                    cost = int(item["cost"])
                    if not all(key) or key in actual or cost < 0 or None in item:
                        raise ValueError
                    actual[key] = cost
        except (csv.Error, ValueError, AttributeError, OSError, TypeError) as exc:
            raise CommandError(
                "Проверьте CSV. Нужны уникальные request и целочисленные cost."
            ) from exc
        failures = 0
        count = 0
        with transaction.atomic():
            cfg = control()
            for row in UsageAttempt.objects.filter(day=day, ceiling__gt=0).iterator():
                count += 1
                if (
                    row.state == "no_charge"
                    and row.cost == 0
                    and not row.request_id
                    and row.evidence
                    and row.corrections
                ):
                    continue
                if (
                    not row.request_id
                    or row.cost is None
                    or actual.pop((row.account, row.request_id), None) != row.cost
                    or row.state not in ("done", "error", "verified")
                ):
                    failures += 1
            if failures or actual:
                cfg.stopped = True
                cfg.review_days = sorted(set(cfg.review_days + [day.isoformat()]))
            else:
                cfg.review_days = [d for d in cfg.review_days if d != day.isoformat()]
            cfg.save(update_fields=["stopped", "review_days"])
        if failures or actual:
            raise CommandError(
                f"ИИ остановлен. Не совпали {failures} записей CRM, лишних у провайдера {len(actual)}."
            )
        self.stdout.write(f"Сверено операций за {day}: {count}.")
