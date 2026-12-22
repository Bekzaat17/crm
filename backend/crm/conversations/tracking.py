"""Отслеживание чатов: сотрудник один раз включает галочку, дальше расширение
само передаёт новые сообщения этого чата в выбранное обращение."""

from django.db import transaction
from django.db.models import Q

from crm.core.errors import ApiError
from crm.core.phones import phone_digits
from crm.core.validation import clean_text, identifier, optional
from crm.intake.services import Inquiry, clean_phone, default_branch, register
from crm.sales.models import LeadActivity, PipelineStage
from crm.sales.selectors import clients_for, find_lead, leads_for
from crm.sales.services import company_branch
from crm.sales.sources import active_sources

from .models import Conversation, Source
from .validation import clean_external_id, clean_source, require_extension_source


def _visible(member, source, external_id):
    """Диалог компании, если его обращение доступно сотруднику."""
    conversation = (
        Conversation.objects.select_related("lead__client")
        .filter(
            organization_id=member.organization_id,
            account__isnull=True,
            source=source,
            external_id=external_id,
        )
        .first()
    )
    if conversation and leads_for(member).filter(pk=conversation.lead_id).exists():
        return conversation
    return None


def summary(conversation):
    if conversation is None:
        return {"tracked": False}
    return {
        "tracked": conversation.tracking,
        "conversation_id": str(conversation.id),
        "lead": {
            "id": str(conversation.lead_id),
            "title": conversation.lead.title,
            "client_name": conversation.lead.client.name,
        },
        "message_count": conversation.messages.count(),
    }


def server_chat(member, source, address):
    """Return False for extension mode, None when QR owns an ambiguous or missing chat."""
    if source != "whatsapp":
        return False
    from crm.channels.models import ChannelAccount, ChatAlias

    accounts = ChannelAccount.objects.filter(
        organization_id=member.organization_id,
        provider="waha",
        waha_slot__isnull=False,
        external_id__gt="",
    )
    if not accounts.exists():
        return False
    address = address.replace("@s.whatsapp.net", "@c.us")
    aliases = ChatAlias.objects.filter(account__in=accounts, address=address).values(
        "conversation_id"
    )
    chats = list(
        Conversation.objects.select_related("lead__client", "account__branch").filter(
            Q(external_id=address) | Q(pk__in=aliases),
            organization_id=member.organization_id,
            account__in=accounts.filter(is_active=True),
            lead__in=leads_for(member),
            source=source,
        )[:2]
    )
    return chats[0] if len(chats) == 1 else None


def lookup(member, query):
    server = server_chat(
        member,
        clean_source(query.get("source")),
        clean_external_id(query.get("external_id")),
    )
    if server is not False:
        result = summary(server)
        result["server"] = True
        if server:
            result["channel"] = f"{server.account.name} · {server.account.branch.name}"
        return result
    return summary(
        _visible(
            member,
            clean_source(query.get("source")),
            clean_external_id(query.get("external_id")),
        )
    )


@transaction.atomic
def track(context, data):
    member = context.member
    source, external_id = (
        clean_source(data.get("source")),
        clean_external_id(data.get("external_id")),
    )
    require_extension_source(member, source)
    lead = find_lead(member, identifier(data.get("lead_id")), lock=True)
    title = clean_text(data.get("title"), "Название диалога", 200)
    conversation, created = Conversation.objects.select_for_update().get_or_create(
        organization_id=member.organization_id,
        account=None,
        source=source,
        external_id=external_id,
        defaults=dict(lead=lead, title=title, created_by=member.user),
    )
    if not created and conversation.lead_id != lead.id:
        # Чат привязан к обращению, которое сотрудник не видит: не трогаем.
        visible = leads_for(member).filter(pk=conversation.lead_id).exists()
        if not visible or conversation.messages.exists():
            raise ApiError(
                "Этот чат уже привязан к другому обращению. Измените привязку в CRM.",
                409,
            )
        conversation.lead = lead
    conversation.title = title
    conversation.tracking = True
    conversation.save()
    LeadActivity.objects.create(
        lead=lead,
        actor=member.user,
        kind="import",
        text=f"Включено отслеживание чата {Source(source).label}",
    )
    return summary(conversation)


@transaction.atomic
def untrack(context, data):
    member = context.member
    conversation = _visible(
        member,
        clean_source(data.get("source")),
        clean_external_id(data.get("external_id")),
    )
    if conversation is None:
        raise ApiError("Чат не отслеживается.", 404)
    conversation.tracking = False
    conversation.save(update_fields=["tracking", "updated_at"])
    LeadActivity.objects.create(
        lead=conversation.lead,
        actor=member.user,
        kind="import",
        text=f"Выключено отслеживание чата {conversation.get_source_display()}",
    )
    return summary(conversation)


def match_leads(member, raw_phone, limit=10):
    """Обращения клиентов с этим номером. Номер не уникален: семьи делят телефон,
    поэтому возвращается список, выбор подтверждает сотрудник."""
    digits = phone_digits(raw_phone) if isinstance(raw_phone, str) else ""
    if len(digits) < 6:
        return []
    clients = clients_for(member).filter(
        Q(phone_digits=digits) | Q(contacts__phone_digits=digits)
    )
    leads = (
        leads_for(member)
        .filter(client__in=clients)
        .select_related("client", "stage")
        .order_by("-updated_at")[:50]
    )
    # Открытые обращения выше закрытых.
    ordered = sorted(leads, key=lambda lead: lead.stage.kind != PipelineStage.Kind.OPEN)
    return ordered[:limit]


@transaction.atomic
def create_lead(context, data):
    """Обращение прямо из чата: заявка через фасад приёма, ответственный —
    сотрудник, который ведёт переписку; чат сразу отслеживается."""
    member = context.member
    source = clean_source(data.get("source"))
    external_id = clean_external_id(data.get("external_id"))
    require_extension_source(member, source)
    if Conversation.objects.filter(
        organization_id=member.organization_id,
        account__isnull=True,
        source=source,
        external_id=external_id,
    ).exists():
        raise ApiError("Этот чат уже привязан к обращению.", 409)
    label = Source(source).label
    raw_phone = optional(data, "phone", 40, "Телефон")
    inquiry = Inquiry(
        phone=clean_phone(raw_phone) if raw_phone else "",
        caller_name=clean_text(data.get("caller_name"), "Кто пишет", 240),
        relationship=optional(data, "relationship", 80, "Кем приходится"),
        patient_name=optional(data, "patient_name", 240, "Имя пациента"),
        title=f"Переписка в {label}",
        profile={
            **{
                k: data[k]
                for k in (
                    "contact_target",
                    "contact_hours",
                    "language",
                    "preferred_channel",
                )
                if k in data
            },
            "source": label
            if active_sources(member.organization_id).filter(name=label).exists()
            else "",
        },
    )
    lead = register(
        member.user,
        member.organization_id,
        inquiry,
        branch=company_branch(member.organization_id, data["branch_id"])
        if data.get("branch_id")
        else (
            member.branch
            if member.branch_id and member.branch.is_active
            else default_branch(member.organization_id)
        ),
        assignee=member,
        fallback=member,
        note=f"Обращение создано из чата {label}",
        by_staff=True,
    )
    return track(
        context,
        {
            "source": source,
            "external_id": external_id,
            "lead_id": str(lead.id),
            "title": data.get("title") or inquiry.caller_name,
        },
    )
