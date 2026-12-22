from . import templates
from .providers import kit_class
from .services import webhook_url


def channel_data(account):
    """Ключи провайдера не возвращаются: только видимые сведения о канале."""
    return {
        "id": str(account.id),
        "auto_reply": account.auto_reply,
        "last_checked": account.last_checked,
        "recovery": {
            k: account.recovery[k]
            for k in (
                "through",
                "restored",
                "start",
                "offset",
                "error",
                "review",
                "applying",
            )
            if k in account.recovery
        },
        "provider": account.provider,
        "provider_label": account.get_provider_display(),
        "name": account.name,
        "external_id": account.external_id,
        "source": account.source,
        "branch_id": str(account.branch_id),
        "is_active": account.is_active,
        "webhook_url": webhook_url(account),
        "last_event_at": account.last_event_at.isoformat()
        if account.last_event_at
        else "",
        "last_error": account.last_error,
        "supports_templates": kit_class(account.provider).supports_templates,
        "templates": account.templates,
        "version": account.version,
    }


def reply_options(account, last_inbound_at):
    """Как сейчас ответить клиенту в канале: свободным текстом или шаблоном."""
    if account is None or not account.is_active:
        return {
            "can_reply": False,
            "window_open": False,
            "closed_hint": "",
            "templates": [],
        }
    kit = kit_class(account.provider)
    return {
        "can_reply": True,
        "window_open": kit.window_open(last_inbound_at),
        "closed_hint": kit.closed_window,
        "templates": [
            {**t, "variables": templates.variables(t["text"])}
            for t in (account.templates if kit.supports_templates else [])
        ],
    }
