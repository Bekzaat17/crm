"""Уведомления, вызванные доменными событиями.

Текст нейтральный, без данных клиента (как у напоминаний): подробности
сотрудник видит в CRM после входа.
"""

from crm.events.registry import subscriber
from crm.events.types import EventType
from crm.organizations.models import Membership
from crm.sales.models import Lead

from .reminders import SUBJECT
from .services import enabled_channels, enqueue

ASSIGNED_TEXT = "Вам назначено обращение. Откройте CRM, чтобы посмотреть подробности."


@subscriber(
    "notifications.lead_assigned", EventType.LEAD_CREATED, EventType.LEAD_ASSIGNED
)
def notify_new_assignee(event):
    """Сообщить ответственному, если обращение ему назначил другой сотрудник."""
    member = (
        Membership.objects.filter(
            pk=event.data.get("assignee_id"),
            organization_id=event.organization_id,
            is_active=True,
        )
        .select_related("user")
        .first()
    )
    if member is None or member.user_id == event.actor_id:
        return
    # Пока событие ждало очереди, обращение могли передать дальше.
    if not Lead.objects.filter(
        pk=event.subject_id, organization_id=event.organization_id, assignee=member
    ).exists():
        return
    for channel in enabled_channels(member.user):
        enqueue(
            channel=channel,
            kind="lead.assigned",
            dedup_key=f"event:{event.id}:{channel}",
            subject=SUBJECT,
            body=ASSIGNED_TEXT,
            url=f"/c/{event.organization_id}/leads/{event.subject_id}",
            user=member.user,
        )
