"""События обращений: состав данных каждого события задан здесь.

Вызываются из сервисов внутри их транзакции, после сохранения обращения.
"""

from crm.events.bus import publish, publish_many
from crm.events.types import EventType


def lead_created(lead, actor):
    publish(
        EventType.LEAD_CREATED,
        organization_id=lead.organization_id,
        subject_id=lead.id,
        actor=actor,
        data={
            "stage_id": lead.stage_id,
            "stage_kind": lead.stage.kind,
            "assignee_id": lead.assignee_id,
            "branch_id": lead.branch_id,
        },
    )


def lead_changed(lead, actor, *, previous_stage_id, previous_assignee_id):
    """Смена этапа и смена ответственного — отдельные события."""
    if lead.stage_id != previous_stage_id:
        publish(
            EventType.LEAD_STAGE_CHANGED,
            organization_id=lead.organization_id,
            subject_id=lead.id,
            actor=actor,
            data={
                "from_stage_id": previous_stage_id,
                "stage_id": lead.stage_id,
                "stage_kind": lead.stage.kind,
            },
        )
    if lead.assignee_id != previous_assignee_id:
        publish(
            EventType.LEAD_ASSIGNED,
            organization_id=lead.organization_id,
            subject_id=lead.id,
            actor=actor,
            data={
                "previous_assignee_id": previous_assignee_id,
                "assignee_id": lead.assignee_id,
            },
        )


def leads_moved(lead_ids, actor, *, from_stage, to_stage, reason):
    """Перенос обращений без участия менеджера, например при архивировании этапа."""
    publish_many(
        EventType.LEAD_STAGE_CHANGED,
        organization_id=to_stage.organization_id,
        subject_ids=lead_ids,
        actor=actor,
        data={
            "from_stage_id": from_stage.id,
            "stage_id": to_stage.id,
            "stage_kind": to_stage.kind,
            "reason": reason,
        },
    )


def lead_contacted(lead, actor, outcome):
    publish(
        EventType.LEAD_CONTACTED,
        organization_id=lead.organization_id,
        subject_id=lead.id,
        actor=actor,
        data={"outcome": outcome.value, "stage_kind": lead.stage.kind},
    )
