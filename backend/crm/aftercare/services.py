"""Сопровождение после выписки (Facade).

Доступ — через обращение с поступлением: сотрудник ведёт сопровождение
тех обращений, которые видит. Изменения сериализуются блокировкой
обращения.
"""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date

from crm.core.errors import ApiError
from crm.core.validation import identifier, optional, require_version
from crm.organizations.context import get_membership
from crm.sales.models import Lead, LeadActivity, PipelineStage
from crm.sales.selectors import find_lead, leads_for
from crm.sales.services import open_lead
from crm.sales.sources import active_sources

from .models import AftercareCase, AftercareCheckin
from .outcomes import policy_for
from .plans import add_checkin, build_plan

Status = AftercareCase.Status
READMISSION_SOURCE = "Повторное обращение"
MAX_DISCHARGE_AGE = timedelta(days=730)


def cases_for(member):
    return AftercareCase.objects.filter(lead__in=leads_for(member))


def _discharge_date(value):
    day = parse_date(value) if isinstance(value, str) else None
    today = timezone.localdate()
    if day is None or day > today or day < today - MAX_DISCHARGE_AGE:
        raise ApiError("Укажите дату выписки не позже сегодняшнего дня.")
    return day


@transaction.atomic
def discharge(actor, company_id, lead_id, data):
    """Отметить выписку и запланировать контакты сопровождения."""
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id, lock=True)
    if lead.stage.kind != PipelineStage.Kind.ADMITTED:
        raise ApiError("Выписку отмечают у обращения на этапе «Поступил».", 409)
    if AftercareCase.objects.filter(lead=lead).exists():
        raise ApiError("Сопровождение по этому обращению уже начато.", 409)
    case = AftercareCase.objects.create(
        organization_id=company_id,
        lead=lead,
        discharged_on=_discharge_date(data.get("discharged_on")),
        created_by=actor,
    )
    planned = build_plan(case, actor)
    LeadActivity.objects.create(
        lead=lead,
        actor=actor,
        kind="aftercare",
        text=(
            f"Отмечена выписка {case.discharged_on:%d.%m.%Y}: "
            f"запланировано контактов сопровождения — {len(planned)}"
        ),
    )
    if not planned:
        _close(case, Status.COMPLETED)
    return case


def _find_checkin(member, checkin_id):
    checkin = (
        AftercareCheckin.objects.select_related("case", "task")
        .filter(pk=identifier(checkin_id), case__organization_id=member.organization_id)
        .first()
    )
    if checkin is None:
        raise ApiError("Контакт не найден.", 404)
    # Доступ и блокировка — через обращение сопровождения.
    find_lead(member, checkin.case.lead_id, lock=True)
    return AftercareCheckin.objects.select_for_update().get(pk=checkin.pk)


def _open_checkins(case):
    return case.checkins.filter(completed_at__isnull=True)


def _cancel_open(case):
    """Будущие контакты больше не нужны: задачи удаляются вместе с ними."""
    for checkin in _open_checkins(case).select_related("task"):
        task = checkin.task
        checkin.delete()
        task.delete()


def _close(case, status):
    case.status = status
    case.closed_at = timezone.now()
    case.version += 1
    case.save()


def _readmission(actor, case, lead):
    """Срыв: повторное обращение в ту же карточку клиента."""
    source = (
        READMISSION_SOURCE
        if active_sources(lead.organization_id).filter(name=READMISSION_SOURCE).exists()
        else ""
    )
    assignee = lead.assignee if lead.assignee.is_active else None
    if assignee is None:
        raise ApiError("Ответственный за обращение отключён. Назначьте другого.", 409)
    readmission = open_lead(
        actor,
        lead.organization_id,
        lead.client,
        assignee=assignee,
        branch=lead.branch,
        title="Повторное поступление",
        profile={
            "source": source,
            "caller_id": str(lead.caller_id) if lead.caller_id else None,
            "addiction": lead.addiction,
            "urgent": True,
        },
        note="Срыв после выписки: открыто повторное обращение",
    )
    case.readmission = readmission
    return readmission


@transaction.atomic
def record_checkin(actor, company_id, checkin_id, data):
    member = get_membership(actor, company_id)
    checkin = _find_checkin(member, checkin_id)
    if checkin.completed_at:
        raise ApiError("Итог этого контакта уже отмечен.", 409)
    policy = policy_for(data.get("outcome"))
    case = AftercareCase.objects.select_for_update().get(pk=checkin.case_id)
    lead = Lead.objects.get(pk=case.lead_id)
    now = timezone.now()
    checkin.outcome = policy.outcome
    checkin.note = optional(data, "note", 1000, "Комментарий")
    checkin.completed_by = actor
    checkin.completed_at = now
    checkin.save()
    task = checkin.task
    task.completed_at = now
    task.version += 1
    task.save(update_fields=["completed_at", "version"])
    text = f"Сопровождение, {checkin.label}: {policy.outcome.label.lower()}"
    if checkin.note:
        text += f". {checkin.note}"
    LeadActivity.objects.create(lead=lead, actor=actor, kind="aftercare", text=text)
    if policy.followup:
        days, label = policy.followup
        add_checkin(case, timezone.localdate() + timedelta(days=days), label, actor)
    if policy.readmit:
        _readmission(actor, case, lead)
        _cancel_open(case)
    if policy.case_status:
        _close(case, policy.case_status)
    elif case.status == Status.ACTIVE and not _open_checkins(case).exists():
        _close(case, Status.COMPLETED)
    return checkin


@transaction.atomic
def close_case(actor, company_id, case_id, data):
    """Завершить сопровождение досрочно: связь потеряна или завершено."""
    member = get_membership(actor, company_id)
    case = cases_for(member).filter(pk=identifier(case_id)).first()
    if case is None:
        raise ApiError("Сопровождение не найдено.", 404)
    find_lead(member, case.lead_id, lock=True)
    case = AftercareCase.objects.select_for_update().get(pk=case.pk)
    require_version(case, data, "Сопровождение изменилось. Обновите страницу.")
    status = data.get("status")
    if status not in (Status.COMPLETED, Status.LOST):
        raise ApiError("Выберите, как завершить сопровождение.")
    if case.status != Status.ACTIVE:
        raise ApiError("Сопровождение уже завершено.", 409)
    _cancel_open(case)
    _close(case, status)
    LeadActivity.objects.create(
        lead_id=case.lead_id,
        actor=actor,
        kind="aftercare",
        text=f"Сопровождение завершено: {Status(status).label.lower()}",
    )
    return case
