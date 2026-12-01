import uuid

from django.db import models

from crm.organizations.models import Organization
from crm.sales.models import Lead


class Scenario(models.Model):
    """Включённый в компании рецепт с её параметрами."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="scenarios"
    )
    recipe = models.CharField(max_length=40)
    enabled = models.BooleanField(default=True)
    params = models.JSONField(default=dict, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "enabled", "recipe"])]


class ScenarioRun(models.Model):
    """Запуск сценария по обращению. Ключ запуска не повторяется — повтор
    события или проверки не выполняет действия второй раз. Название хранится
    в запуске: журнал в карточке остаётся и после удаления сценария."""

    id = models.BigAutoField(primary_key=True)
    scenario = models.ForeignKey(
        Scenario, null=True, on_delete=models.SET_NULL, related_name="runs"
    )
    title = models.CharField(max_length=160)
    lead = models.ForeignKey(
        Lead, on_delete=models.CASCADE, related_name="scenario_runs"
    )
    key = models.CharField(max_length=120)
    summary = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["scenario", "lead", "key"], name="crm_unique_scenario_run"
            )
        ]
        indexes = [models.Index(fields=["lead", "-created_at"])]
