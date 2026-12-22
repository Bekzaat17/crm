"""Подтверждение предложений сотрудником. Модель не вызывает операции CRM."""

from django.db import transaction

from crm.core.errors import ApiError
from crm.core.validation import require_version
from crm.organizations.context import get_membership
from crm.sales.models import LeadActivity, PipelineStage
from crm.sales.selectors import find_lead
from crm.sales.services import update_lead
from crm.work.services import create_task, update_task


def contacted_stage(lead):
    if lead.stage.kind != "open" or lead.stage.name != "Новое":
        return None
    if (
        not lead.conversations.filter(messages__direction="in")
        .filter(messages__direction="out")
        .exists()
    ):
        return None
    return PipelineStage.objects.filter(
        organization_id=lead.organization_id,
        is_active=True,
        kind="open",
        name="Связались",
    ).first()


def _confirm(actor, org, lead, run, data):
    from .billing import grants
    from .router import resolve
    from .services import context_stamp, settings_for

    cfg = settings_for(org)
    kit = resolve(cfg, run.kind)
    if data.get("fields") and (
        not cfg.features.get("fill", not (kit and kit.external))
        or "fill" not in grants(org, kit)
    ):
        raise ApiError("Заполнение полей отключено.", 409)
    if (
        run.applied.get("undone")
        or (
            run.applied
            and (run.kind != "background" or data.get("task") or data.get("contacted"))
        )
        or lead.version != run.applied.get("version", run.source_version)
        or context_stamp(lead) != run.context_stamp
    ):
        raise ApiError("Разбор уже применён или устарел. Обновите карточку.", 409)
    fields = data.get("fields", [])
    allowed = ("readiness", "addiction", "urgent")
    if not isinstance(fields, list) or any(
        key not in allowed
        or key in run.applied.get("before", {})
        or not run.result.get(key)
        for key in fields
    ):
        raise ApiError("Проверьте выбранные поля.")
    changes = {key: run.result[key] for key in fields}
    before = {key: getattr(lead, key) for key in changes}
    if data.get("contacted") is True:
        stage = contacted_stage(lead)
        if not stage:
            raise ApiError("Нужна двусторонняя переписка и этап «Новое».", 409)
        before["stage"] = str(lead.stage_id)
        changes["stage"] = str(stage.id)
    if not changes and not data.get("task"):
        raise ApiError("Выберите изменение или задачу.")
    if changes:
        lead = update_lead(actor, org, lead.pk, dict(changes, version=lead.version))
    record = {
        **run.applied,
        "version": lead.version,
        "before": {**run.applied.get("before", {}), **before},
    }
    if data.get("task"):
        task = data["task"]
        if (
            not isinstance(task, dict)
            or lead.stage.kind != "open"
            or lead.contact_target == "none"
        ):
            raise ApiError("Проверьте этап и разрешение на связь.", 409)
        saved = create_task(
            actor,
            org,
            lead.pk,
            {"kind": "other", "title": task.get("title"), "due_at": task.get("due_at")},
        )
        record.update(task_id=str(saved.pk), task_version=saved.version)
    return record


def _undo(actor, org, lead, run):
    record = run.applied
    if record.get("undone") or record.get("version") != lead.version:
        raise ApiError("Карточка изменилась или действие уже отменено.", 409)
    if record["before"]:
        update_lead(actor, org, lead.pk, dict(record["before"], version=lead.version))
    if record.get("task_id"):
        update_task(
            actor,
            org,
            record["task_id"],
            {"version": record["task_version"], "cancelled": True},
        )
    return {**record, "undone": True}


@transaction.atomic
def apply(actor, org, lead_id, run_id, data):
    member = get_membership(actor, org)
    lead = find_lead(member, lead_id, lock=True)
    require_version(lead, data, "Карточка изменилась. Обновите страницу.")
    run = (
        lead.assistant_runs.select_for_update()
        .filter(
            pk=run_id,
            organization_id=org,
            status="done",
            kind__in=("analysis", "call", "background"),
        )
        .first()
    )
    if not run:
        raise ApiError("Разбор не найден.", 404)
    undo = data.get("undo") is True
    run.applied = (
        _undo(actor, org, lead, run) if undo else _confirm(actor, org, lead, run, data)
    )
    run.save(update_fields=["applied"])
    LeadActivity.objects.create(
        lead=lead,
        actor=actor,
        kind="assistant",
        text="Изменения по разбору отменены"
        if undo
        else "Предложения помощника подтверждены сотрудником",
    )
    return run
