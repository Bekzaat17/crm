from django.db import models
from django.utils import timezone

from crm.accounts.models import User
from crm.organizations.models import Organization

from .types import EventType


class DomainEvent(models.Model):
    """Неизменяемый факт изменения в компании.

    `data` содержит только идентификаторы и значения справочников, без
    персональных данных: подписчик читает актуальное состояние сам.
    """

    id = models.BigAutoField(primary_key=True)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="+"
    )
    type = models.CharField(max_length=60, choices=EventType.choices)
    subject_id = models.UUIDField()
    actor = models.ForeignKey(
        User, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    data = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(fields=["organization", "type", "occurred_at"]),
            models.Index(fields=["subject_id"]),
        ]


class EventDelivery(models.Model):
    """Доставка события одному подписчику (запись очереди `core/outbox`)."""

    class Status(models.TextChoices):
        PENDING = "pending", "В очереди"
        SENDING = "sending", "Обрабатывается"
        RETRY = "retry", "Ожидает повтора"
        DONE = "done", "Обработано"
        FAILED = "failed", "Не обработано"

    id = models.BigAutoField(primary_key=True)
    event = models.ForeignKey(
        DomainEvent, on_delete=models.CASCADE, related_name="deliveries"
    )
    subscriber = models.CharField(max_length=80)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    lease_id = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=120, blank=True)
    done_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "subscriber"], name="crm_unique_event_delivery"
            )
        ]
        indexes = [models.Index(fields=["status", "next_attempt_at"])]
