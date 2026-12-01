import uuid

from django.db import models

from crm.accounts.models import User
from crm.organizations.models import Organization
from crm.sales.models import Lead
from crm.work.models import FollowUpTask


class AftercareCase(models.Model):
    """Сопровождение выпускника после выписки по обращению с поступлением."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Сопровождается"
        RELAPSE = "relapse", "Срыв"
        COMPLETED = "completed", "Завершено"
        LOST = "lost", "Связь потеряна"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="+"
    )
    lead = models.OneToOneField(
        Lead, on_delete=models.CASCADE, related_name="aftercare"
    )
    discharged_on = models.DateField("Дата выписки")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ACTIVE
    )
    # Обращение «Повторное поступление», открытое после срыва.
    readmission = models.ForeignKey(
        Lead, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["active", "relapse", "completed", "lost"]
                ),
                name="crm_valid_aftercare_status",
            )
        ]
        indexes = [models.Index(fields=["organization", "status"])]


class AftercareCheckin(models.Model):
    """Плановый контакт с выпускником; напоминание — связанная задача."""

    class Outcome(models.TextChoices):
        STABLE = "stable", "Стабилен"
        STRUGGLING = "struggling", "Трудности"
        NO_CONTACT = "no_contact", "Не дозвонились"
        RELAPSE = "relapse", "Срыв"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(
        AftercareCase, on_delete=models.CASCADE, related_name="checkins"
    )
    task = models.OneToOneField(
        FollowUpTask, on_delete=models.CASCADE, related_name="aftercare_checkin"
    )
    label = models.CharField(max_length=80)
    due_on = models.DateField()
    outcome = models.CharField(
        max_length=20, choices=Outcome.choices, blank=True, default=""
    )
    note = models.CharField(max_length=1000, blank=True)
    completed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["case", "due_on"])]
