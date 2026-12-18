from crm.channels.serializers import reply_options
from crm.sales.followup import can_reply_to

from .models import Message


def token_data(token, secret=None):
    data = {
        "id": str(token.id),
        "name": token.name,
        "user": token.user.name,
        "created_at": token.created_at.isoformat(),
        "expires_at": token.expires_at.isoformat(),
        "last_used_at": token.last_used_at.isoformat() if token.last_used_at else None,
        "revoked": token.revoked_at is not None,
    }
    if secret:
        data["secret"] = secret  # показывается только при выдаче
    return data


def message_data(message):
    return {
        "id": str(message.id),
        "direction": message.direction,
        "author": message.author,
        "sent_at": message.sent_at.isoformat() if message.sent_at else None,
        "text": message.text,
        "has_attachment": message.has_attachment,
        # Статус отправки ответа через канал компании; у импорта его нет.
        "delivery": getattr(getattr(message, "delivery", None), "status", ""),
    }


def _last_inbound_at(messages):
    """Последнее сообщение клиента — от него отсчитывается окно ответа."""
    return max(
        (
            m.sent_at
            for m in messages
            if m.direction == Message.Direction.INCOMING and m.sent_at
        ),
        default=None,
    )


def conversation_data(conversation, limit=200):
    # Сообщения и импорты предзагружены в selectors.lead_conversations.
    messages = list(reversed(conversation.recent_messages))
    total = conversation.total_messages
    return {
        "id": str(conversation.id),
        "source": conversation.source,
        "source_label": conversation.get_source_display(),
        "title": conversation.title,
        "waha": bool(
            conversation.account_id and conversation.account.provider == "waha"
        ),
        "channel": conversation.account.name if conversation.account_id else "",
        **reply_options(
            conversation.account
            if conversation.account_id and can_reply_to(conversation.lead, conversation)
            else None,
            conversation.last_inbound,
        ),
        "message_count": total,
        "messages": [message_data(m) for m in messages[-limit:]],
        "imports": [
            {
                "created_at": b.created_at.isoformat(),
                "received": b.received,
                "created": b.created,
                "note": b.history_note,
                "by": b.imported_by.name,
            }
            for b in conversation.recent_imports
        ],
    }


def lead_option(lead):
    return {
        "id": str(lead.id),
        "title": lead.title,
        "client_name": lead.client.name,
        "stage": lead.stage.name,
    }
