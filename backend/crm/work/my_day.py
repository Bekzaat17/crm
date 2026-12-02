"""«Мой день»: что сотруднику сделать сегодня по своим обращениям.

Собирает в одном ответе то, что раньше было разбросано по разделам: кому
не ответили (заявки и мессенджеры), просроченные и сегодняшние задачи
(звонки, выезды, сопровождение) и наступившие контакты. Руководитель видит
ещё сводку по команде. День — по часовому поясу CRM.
"""

from datetime import datetime, time, timedelta

from django.utils import timezone

from crm.intake.selectors import inbox
from crm.organizations.permissions import Perm, can
from crm.sales.selectors import leads_for
from crm.sales.serializers import lead_data

from .selectors import open_leads, tasks_for
from .serializers import task_data

LIMIT = 10
LEAD_RELATED = ("client", "assignee__user", "stage", "caller", "referrer")
TASK_RELATED = ("lead__client", "lead__assignee__user")


def _section(queryset, serialize):
    return {
        "count": queryset.count(),
        "items": [serialize(item) for item in queryset[:LIMIT]],
    }


def my_day(member, now=None):
    now = now or timezone.now()
    end_of_day = timezone.make_aware(
        datetime.combine(timezone.localdate(now) + timedelta(days=1), time.min)
    )
    open_tasks = (
        tasks_for(member)
        .filter(lead__assignee=member, completed_at__isnull=True)
        .select_related(*TASK_RELATED)
        .order_by("due_at", "id")
    )
    data = {
        "waiting": _section(inbox(member).filter(assignee=member), lead_data),
        "overdue": _section(open_tasks.filter(due_at__lte=now), task_data),
        "today": _section(
            open_tasks.filter(due_at__gt=now, due_at__lt=end_of_day), task_data
        ),
        "contacts": _section(
            open_leads(leads_for(member))
            .filter(assignee=member, next_contact_at__lt=end_of_day)
            .select_related(*LEAD_RELATED)
            .order_by("next_contact_at", "id"),
            lead_data,
        ),
        "team": None,
    }
    if can(member, Perm.VIEW_ALL_LEADS):
        data["team"] = {
            "waiting": inbox(member).count(),
            "overdue": tasks_for(member)
            .filter(completed_at__isnull=True, due_at__lte=now)
            .count(),
        }
    return data
