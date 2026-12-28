from django.db import transaction
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.validation import aware_datetime, optional, require_version
from crm.organizations.context import get_membership
from crm.sales.models import LeadActivity
from crm.sales.selectors import find_lead

from .kinds import policy_for
from .models import FollowUpTask
from .selectors import find_task


def check_contact(lead, kind):
    if kind == "call" and lead.contact_target == "none":
        raise ApiError("По этому обращению нельзя звонить.", 409)


def parse_due_at(value):
    return aware_datetime(
        value, "Укажите срок задачи с датой, временем и часовым поясом."
    )


def _apply_details(task, data):
    """Вид, название, адрес и состав выезда; возвращает строки истории."""
    changes = []
    policy = policy_for(data.get("kind", task.kind))
    if policy.kind != task.kind:
        task.kind = policy.kind
        changes.append(f"Вид задачи: {task.get_kind_display()}")
    if "title" in data:
        title = policy.title(optional(data, "title", 240, "Что нужно сделать"))
        if title != task.title:
            task.title = title
            changes.append("Изменено название задачи")
    for field, label, history in (
        ("location", "Адрес", "Изменён адрес выезда"),
        ("team", "Кто едет", "Изменён состав выезда"),
    ):
        if field in data:
            value = optional(data, field, 300, label)
            if value != getattr(task, field):
                setattr(task, field, value)
                changes.append(history)
    policy.validate(task)
    return changes


@transaction.atomic
def create_task(actor, company_id, lead_id, data):
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id, lock=True)
    task = FollowUpTask(
        lead=lead, created_by=actor, due_at=parse_due_at(data.get("due_at"))
    )
    _apply_details(task, {"title": "", **data})
    if not task.completed_at and not task.cancelled_at:
        check_contact(task.lead, task.kind)
    task.save()
    LeadActivity.objects.create(
        lead=lead,
        actor=actor,
        kind="task",
        text=f"Добавлена задача ({task.get_kind_display()}): {task.title}",
    )
    return task


def cancel_obsolete_calls(lead):
    """Вызывается под блокировкой обращения. Ручные задачи и сопровождение без условия."""
    from django.db.models import F

    calls = lead.follow_up_tasks.filter(
        kind="call", created_by=None, completed_at=None, cancelled_at=None
    ).exclude(call_stage_kind="")
    if lead.contact_target != "none":
        calls = calls.exclude(call_stage_kind=lead.stage.kind)
    return calls.update(cancelled_at=timezone.now(), version=F("version") + 1)


def create_system_task(lead, data, note, *, run_id, call_stage_kind):
    """Задача от сценария автоматизации: те же правила вида и названия, что
    у задачи менеджера; автора нет, запись в истории — от имени сценария."""
    task = FollowUpTask(
        lead=lead,
        created_by=None,
        due_at=data["due_at"],
        scenario_run_id=run_id,
        call_stage_kind=call_stage_kind,
    )
    _apply_details(task, {"title": "", **data})
    if not task.completed_at and not task.cancelled_at:
        check_contact(task.lead, task.kind)
    task.save()
    LeadActivity.objects.create(
        lead=lead,
        actor=None,
        kind="task",
        text=f"{note}: задача ({task.get_kind_display()}) «{task.title}»",
    )
    return task


@transaction.atomic
def update_task(actor, company_id, task_id, data):
    member = get_membership(actor, company_id)
    lead = find_lead(member, find_task(member, task_id).lead_id, lock=True)
    task = find_task(member, task_id, lock=True)
    task.lead = lead
    require_version(task, data, "Задача изменилась. Обновите список.")
    if "cancelled" in data:
        if type(data["cancelled"]) is not bool or set(data) - {"cancelled", "version"}:
            raise ApiError("Отмените или восстановите задачу отдельным действием.")
        if task.completed_at or hasattr(task, "aftercare_checkin"):
            raise ApiError(
                "Нельзя отменить выполненную задачу или контакт сопровождения.", 409
            )
        if bool(task.cancelled_at) == data["cancelled"]:
            raise ApiError("Состояние задачи уже изменилось.", 409)
        task.cancelled_at = timezone.now() if data["cancelled"] else None
        changes = ["Задача отменена" if task.cancelled_at else "Задача восстановлена"]
    elif task.cancelled_at:
        raise ApiError("Сначала восстановите отменённую задачу.", 409)
    else:
        changes = _apply_details(task, data)
    if "due_at" in data:
        due_at = parse_due_at(data["due_at"])
        if due_at != task.due_at:
            task.due_at = due_at
            changes.append("Перенесён срок задачи")
    if "completed" in data:
        if not isinstance(data["completed"], bool):
            raise ApiError("Состояние выполнения должно быть логическим значением.")
        # Контакт сопровождения закрывается итогом («Стабилен», «Срыв»…):
        # иначе план сопровождения не узнает, что звонок состоялся.
        if data["completed"] != bool(task.completed_at) and hasattr(
            task, "aftercare_checkin"
        ):
            raise ApiError(
                "Это звонок сопровождения: отметьте итог в карточке обращения.", 409
            )
        if data["completed"] != bool(task.completed_at):
            task.completed_at = timezone.now() if data["completed"] else None
            changes.append(
                "Задача выполнена"
                if task.completed_at
                else "Задача возвращена в работу"
            )
    task.version += 1
    if not task.completed_at and not task.cancelled_at:
        check_contact(task.lead, task.kind)
    task.save()
    if changes:
        LeadActivity.objects.create(
            lead=task.lead,
            actor=actor,
            kind="task",
            text=f"{'; '.join(changes)}: {task.title}",
        )
    return task
