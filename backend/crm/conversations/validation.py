from crm.core.errors import ApiError
from crm.core.validation import clean_text

from .models import Source


def clean_source(value):
    if value not in Source.values:
        raise ApiError("Источник должен быть WhatsApp, Telegram или Instagram.")
    return value


def clean_external_id(value):
    return clean_text(value, "Идентификатор диалога", 200)


def require_extension_source(member, source):
    from crm.channels.models import ChannelAccount
    from crm.core.errors import ApiError

    if (
        source == "whatsapp"
        and ChannelAccount.objects.filter(
            organization_id=member.organization_id,
            provider="waha",
            external_id__gt="",
            waha_slot__isnull=False,
        ).exists()
    ):
        raise ApiError(
            "WhatsApp уже подключён к CRM через QR. Импорт расширения приостановлен.",
            409,
        )
