import uuid

from django.conf import settings
from django.db import models

from crm.accounts.models import User
from crm.sales.models import Lead


class TaskQuerySet(models.QuerySet):
    def sales(self):
        if settings.LEGACY_AFTERCARE:
            return self
        # Старые звонки остаются в БД, но не попадают в очереди менеджеров.
        from crm.aftercare.models import AftercareCheckin

        return self.exclude(pk__in=AftercareCheckin.objects.values("task_id"))


class FollowUpTask(models.Model):
    """Задача наследует компанию и ответственного от обращения."""

    objects = TaskQuerySet.as_manager()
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
    # Условие сохраняем при запуске: сценарий могут изменить или удалить.
    scenario_run = models.ForeignKey(
        "crm.ScenarioRun", null=True, on_delete=models.SET_NULL, related_name="tasks"
    )
    call_stage_kind = models.CharField(max_length=16, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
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


class ShiftTransfer(models.Model):
    """До принятия смены адресат видит только количество обращений."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("crm.Organization", on_delete=models.CASCADE)
    branch = models.ForeignKey("crm.Branch", on_delete=models.PROTECT)
    sender = models.ForeignKey(
        "crm.Membership", on_delete=models.PROTECT, related_name="+"
    )
    recipient = models.ForeignKey(
        "crm.Membership", on_delete=models.PROTECT, related_name="+"
    )
    lead_ids = models.JSONField()
    status = models.CharField(max_length=12, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["sender", "branch"],
                condition=models.Q(status="pending"),
                name="crm_one_pending_shift",
            )
        ]
