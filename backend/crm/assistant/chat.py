from crm.core.errors import ApiError
from crm.sales.followup import can_reply_to

from .models import AssistantRun


def check_chat(chat, lead_id, kind):
    if (
        (
            not chat.tracking
            if not chat.account_id
            else (
                chat.account.provider != "waha"
                or not chat.account.is_active
                or chat.account.organization_id != chat.organization_id
            )
        )
        or chat.lead_id != lead_id
        or chat.organization_id != chat.lead.organization_id
    ):
        raise ApiError("Чат отключён или перенесён.", 409)
    if not chat.messages.exclude(text="").exists():
        raise ApiError("Дождитесь загрузки текста переписки.", 409)
    if kind == AssistantRun.Kind.DRAFT:
        if not can_reply_to(chat.lead, chat) or (
            chat.lead.contact_target
            and not chat.external_id.endswith(("@c.us", "@s.whatsapp.net"))
        ):
            raise ApiError("Проверьте разрешение и адресата для связи.", 409)
        if not chat.messages.filter(direction="in").exclude(text="").exists():
            raise ApiError("В этом чате нет входящего текста.", 409)
