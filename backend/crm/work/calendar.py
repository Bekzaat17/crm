"""Календарь задач на неделю: выезды за пациентом и встречи по дням.

Неделя начинается с понедельника, день — по часовому поясу CRM. Видимость
задач та же, что в списке (`tasks_for`), выполненные тоже показываются.
"""

from datetime import timedelta

from django.utils import timezone

from crm.core.validation import calendar_date

from .selectors import of_kind, start_of_day, tasks_for
from .serializers import TASK_RELATED, task_data

DAYS = 7
LIMIT = 300


def monday_of(value):
    """Понедельник недели с датой ГГГГ-ММ-ДД; пусто — текущая неделя."""
    day = (
        calendar_date(value, "Укажите дату в формате ГГГГ-ММ-ДД.")
        if value
        else timezone.localdate()
    )
    return day - timedelta(days=day.weekday())


def week(member, start="", kind="", *, mine=False):
    monday = monday_of(start)
    queryset = of_kind(tasks_for(member), kind)
    if mine:
        queryset = queryset.filter(lead__assignee=member)
    tasks = list(
        queryset.filter(
            cancelled_at__isnull=True,
            due_at__gte=start_of_day(monday),
            due_at__lt=start_of_day(monday + timedelta(days=DAYS)),
        )
        .exclude(kind="call", lead__contact_target="none", completed_at__isnull=True)
        .select_related(*TASK_RELATED)
        .order_by("due_at", "id")[: LIMIT + 1]
    )
    days = {monday + timedelta(days=offset): [] for offset in range(DAYS)}
    for task in tasks[:LIMIT]:
        days[timezone.localdate(task.due_at)].append(task_data(task))
    return {
        "start": monday.isoformat(),
        "days": [
            {"date": day.isoformat(), "items": items} for day, items in days.items()
        ],
        "truncated": len(tasks) > LIMIT,
        "limit": LIMIT,
    }
