"""План контактов после выписки.

Каждый контакт — задача «Звонок» ответственному на 11:00 нужного дня:
напоминания, раздел «Задачи» и просрочки работают без отдельного кода.
"""

from datetime import date, datetime, time, timedelta

from django.utils import timezone

from crm.work.models import FollowUpTask
from crm.work.services import check_contact

from .models import AftercareCase, AftercareCheckin

# (дней после выписки, подпись)
DEFAULT_PLAN = (
    (7, "1 неделя после выписки"),
    (30, "1 месяц после выписки"),
    (90, "3 месяца после выписки"),
    (180, "6 месяцев после выписки"),
    (365, "1 год после выписки"),
)
CALL_TIME = time(11, 0)
# Отметили выписку с опозданием: давно прошедшие контакты не создаются,
# чтобы не завалить менеджера просрочками.
GRACE = timedelta(days=7)


def due_at(day: date):
    return timezone.make_aware(datetime.combine(day, CALL_TIME))


def add_checkin(case: AftercareCase, day: date, label: str, author=None):
    check_contact(case.lead, "call")
    task = FollowUpTask.objects.create(
        lead=case.lead,
        created_by=author,
        kind=FollowUpTask.Kind.CALL,
        title=f"Сопровождение: {label}",
        due_at=due_at(day),
    )
    return AftercareCheckin.objects.create(
        case=case, task=task, label=label, due_on=day
    )


def build_plan(case: AftercareCase, author, today=None, plan=DEFAULT_PLAN):
    today = today or timezone.localdate()
    created = []
    for days, label in plan:
        day = case.discharged_on + timedelta(days=days)
        if day >= today - GRACE:
            created.append(add_checkin(case, day, label, author))
    return created
