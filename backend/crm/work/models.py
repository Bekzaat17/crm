import uuid

from django.db import models

from crm.accounts.models import User
from crm.sales.models import Lead


class FollowUpTask(models.Model):
    """Задача наследует компанию и ответственного от обращения."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead = models.ForeignKey(
        Lead, on_delete=models.CASCADE, related_name="follow_up_tasks"
    )

    class Kind(models.TextChoices):
        CALL = "call", "Звонок"
        CONSULTATION = "consultation", "Консультация"
        MOTIVATION = "motivation", "Мотивация"
        VISIT = "visit", "Выезд"
        OTHER = "other", "Другое"

    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OTHER)
    title = models.CharField("Задача", max_length=240)
    # Для выезда: адрес и кто едет. Текст не попадает в уведомления.
    location = models.CharField("Адрес", max_length=300, blank=True)
    team = models.CharField("Кто едет", max_length=300, blank=True)
    due_at = models.DateTimeField("Срок", db_index=True)
    # Пусто — задачу поставил сценарий автоматизации.
    created_by = models.ForeignKey(User, null=True, on_delete=models.PROTECT)
    completed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    kind__in=["call", "consultation", "motivation", "visit", "other"]
                ),
                name="crm_valid_task_kind",
            )
        ]
