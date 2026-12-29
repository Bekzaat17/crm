from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from crm.core.errors import ApiError
from crm.sales.models import PipelineStage
from crm.sales.selectors import leads_for

from .kinds import policy_for
from .models import FollowUpTask


def start_of_day(day):
    """Начало дня по часовому поясу CRM."""
    return timezone.make_aware(datetime.combine(day, time.min))


def end_of_today():
    return start_of_day(timezone.localdate() + timedelta(days=1))


def tasks_for(member):
    return FollowUpTask.objects.sales().filter(lead__in=leads_for(member))


def find_task(member, task_id, lock=False):
    queryset = tasks_for(member)
    if lock:
        queryset = queryset.select_for_update()
    task = queryset.filter(pk=task_id).first()
    if task is None:
        raise ApiError("Задача не найдена.", 404)
    return task


def of_kind(queryset, kind):
    """Задачи одного вида; пусто — все виды."""
    return queryset.filter(kind=policy_for(kind).kind) if kind else queryset


def filtered_tasks(member, status, kind=""):
    queryset = of_kind(tasks_for(member), kind)
    now, tomorrow = timezone.now(), end_of_today()
    filters = {
        "open": Q(cancelled_at__isnull=True, completed_at__isnull=True),
        "overdue": Q(
            cancelled_at__isnull=True, completed_at__isnull=True, due_at__lte=now
        ),
        "today": Q(
            cancelled_at__isnull=True,
            completed_at__isnull=True,
            due_at__gt=now,
            due_at__lt=tomorrow,
        ),
        "cancelled": Q(cancelled_at__isnull=False),
        "completed": Q(completed_at__isnull=False),
        "all": Q(),
    }
    if status in ("open", "today", "overdue"):
        queryset = queryset.exclude(kind="call", lead__contact_target="none")
    if status not in filters:
        raise ApiError("Неизвестный фильтр задач.")
    if status == "completed":
        return queryset.filter(filters[status]).order_by("-completed_at", "id")
    return queryset.filter(filters[status]).order_by("due_at", "id")


def open_leads(leads):
    return leads.filter(stage__kind=PipelineStage.Kind.OPEN)


def contacts_due(leads, until):
    """Открытые обращения, по которым наступило время следующего контакта."""
    return (
        open_leads(leads)
        .exclude(contact_target="none")
        .filter(next_contact_at__lte=until)
        .order_by("next_contact_at", "id")
    )
