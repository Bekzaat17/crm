import uuid

from django.db import models
from django.utils import timezone

from crm.accounts.models import User
from crm.organizations.models import Organization
from crm.sales.models import Lead


class AssistantSettings(models.Model):
    """Включение помощника компанией и согласие на внешнего провайдера."""

    organization = models.OneToOneField(
        Organization, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )
    enabled = models.BooleanField(default=False)
    # Обезличенная история уходит в OpenAI или Anthropic только с этим согласием.
    allow_external = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)


class AssistantRun(models.Model):
    """Запрос к помощнику — запись очереди `core/outbox`.

    Аудиозапись звонка хранится зашифрованной только до обработки.
    """

    class Kind(models.TextChoices):
        ANALYSIS = "analysis", "Разбор истории"
        CALL = "call", "Разбор звонка"

    class Status(models.TextChoices):
        PENDING = "pending", "В очереди"
        SENDING = "sending", "Выполняется"
        RETRY = "retry", "Ожидает повтора"
        DONE = "done", "Готово"
        FAILED = "failed", "Не выполнено"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="+"
    )
    lead = models.ForeignKey(
        Lead, on_delete=models.CASCADE, related_name="assistant_runs"
    )
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=120, blank=True)
    audio = models.TextField(blank=True)
    audio_name = models.CharField(max_length=200, blank=True)
    result = models.JSONField(default=dict, blank=True)
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_attempt_at"]),
            models.Index(fields=["lead", "-created_at"]),
        ]
