"""«Мой день»: что сотруднику сделать сегодня по своим обращениям.

Собирает в одном ответе то, что раньше было разбросано по разделам: кому
не ответили (заявки и мессенджеры), просроченные и сегодняшние задачи
(звонки, выезды, сопровождение) и контакты, назначенные до конца дня.
Фильтры те же, что у «Входящих» и «Задач». Руководитель видит ещё сводку
по команде. День — по часовому поясу CRM.
"""

from crm.intake.selectors import inbox
from crm.organizations.permissions import Perm, can
from crm.sales.selectors import leads_for
from crm.sales.serializers import LEAD_RELATED, lead_data

from .selectors import contacts_due, end_of_today, filtered_tasks
from .serializers import TASK_RELATED, task_data

LIMIT = 10


def _section(queryset, serialize):
    items = list(queryset[:LIMIT])
    # Отдельный COUNT нужен, только если записей больше, чем показано.
    count = len(items) if len(items) < LIMIT else queryset.count()
    return {"count": count, "items": [serialize(item) for item in items]}


def _own_tasks(member, status):
    return (
        filtered_tasks(member, status)
        .filter(lead__assignee=member)
        .select_related(*TASK_RELATED)
    )


def my_day(member):
    data = {
        "waiting": _section(inbox(member).filter(assignee=member), lead_data),
        "overdue": _section(_own_tasks(member, "overdue"), task_data),
        "today": _section(_own_tasks(member, "today"), task_data),
        "contacts": _section(
            contacts_due(
                leads_for(member).filter(assignee=member), end_of_today()
            ).select_related(*LEAD_RELATED),
            lead_data,
        ),
        "team": None,
    }
    if can(member, Perm.VIEW_ALL_LEADS):
        data["team"] = {
            "waiting": inbox(member).count(),
            "overdue": filtered_tasks(member, "overdue").count(),
        }
    return data
