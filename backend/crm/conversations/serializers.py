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


def _reply_options(conversation, messages):
    """Как сейчас можно ответить в канале компании: текстом или шаблоном."""
    account = conversation.account
    if account is None or not account.is_active:
        return {"can_reply": False, "window_open": False, "templates": []}
    last_inbound = max(
        (m.sent_at for m in messages if m.direction == "in" and m.sent_at),
        default=None,
    )
    return {
        "can_reply": True,
        "window_open": account.reply_window_open(last_inbound),
        "templates": account.templates if account.supports_templates else [],
    }


def conversation_data(conversation, limit=200):
    # Сообщения и импорты предзагружены в selectors.lead_conversations.
    messages = list(conversation.messages.all())
    total = len(messages)
    return {
        "id": str(conversation.id),
        "source": conversation.source,
        "source_label": conversation.get_source_display(),
        "title": conversation.title,
        "channel": conversation.account.name if conversation.account_id else "",
        **_reply_options(conversation, messages),
        "message_count": total,
        "messages": [message_data(m) for m in messages[max(0, total - limit) :]],
        "imports": [
            {
                "created_at": b.created_at.isoformat(),
                "received": b.received,
                "created": b.created,
                "note": b.history_note,
                "by": b.imported_by.name,
            }
            for b in list(conversation.imports.all())[:10]
        ],
    }


def lead_option(lead):
    return {
        "id": str(lead.id),
        "title": lead.title,
        "client_name": lead.client.name,
        "stage": lead.stage.name,
    }
