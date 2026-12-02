"""Календарь задач на неделю: выезды за пациентом и встречи по дням.

Неделя начинается с понедельника, день — по часовому поясу CRM. Видимость
задач та же, что в списке (`tasks_for`), выполненные тоже показываются.
"""

from datetime import date, datetime, time, timedelta

from django.utils import timezone

from crm.core.errors import ApiError

from .selectors import of_kind, tasks_for
from .serializers import task_data

DAYS = 7
LIMIT = 300
TASK_RELATED = ("lead__client", "lead__assignee__user")


def monday_of(value):
    """Понедельник недели с датой ГГГГ-ММ-ДД; пусто — текущая неделя."""
    try:
        day = date.fromisoformat(value) if value else timezone.localdate()
    except ValueError:
        raise ApiError("Укажите дату в формате ГГГГ-ММ-ДД.")
    if not 2000 <= day.year <= 2100:
        raise ApiError("Укажите дату в формате ГГГГ-ММ-ДД.")
    return day - timedelta(days=day.weekday())


def _moment(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def week(member, start="", kind=""):
    monday = monday_of(start)
    tasks = list(
        of_kind(tasks_for(member), kind)
        .filter(
            due_at__gte=_moment(monday),
            due_at__lt=_moment(monday + timedelta(days=DAYS)),
        )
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
    }
