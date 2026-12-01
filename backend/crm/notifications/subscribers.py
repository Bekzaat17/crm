"""Уведомления, вызванные доменными событиями.

Текст нейтральный, без данных клиента (как у напоминаний): подробности
сотрудник видит в CRM после входа.
"""

from crm.conversations.models import Source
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


@subscriber("notifications.message_received", EventType.MESSAGE_RECEIVED)
def notify_about_message(event):
    """Клиент написал в мессенджер: сообщить ответственному. Сообщение,
    которое сотрудник сам передал расширением, уведомления не создаёт."""
    lead = (
        Lead.objects.filter(pk=event.subject_id, organization_id=event.organization_id)
        .select_related("assignee__user")
        .first()
    )
    if lead is None or not lead.assignee.is_active:
        return
    user = lead.assignee.user
    if user.pk == event.actor_id:
        return
    source = Source(event.data["source"]).label
    for channel in enabled_channels(user):
        enqueue(
            channel=channel,
            kind="message.received",
            dedup_key=f"event:{event.id}:{channel}",
            subject=SUBJECT,
            body=f"Клиент написал в {source}. Откройте CRM, чтобы ответить.",
            url=f"/c/{event.organization_id}/leads/{event.subject_id}",
            user=user,
        )
