"""События переписки."""

from crm.events.bus import publish
from crm.events.types import EventType


def message_received(lead, conversation, actor=None):
    """Клиент написал; actor — сотрудник, передавший сообщение расширением."""
    from crm.assistant.automatic import schedule

    schedule(lead, conversation)
    publish(
        EventType.MESSAGE_RECEIVED,
        organization_id=lead.organization_id,
        subject_id=lead.id,
        actor=actor,
        data={"conversation_id": conversation.id, "source": conversation.source},
    )
