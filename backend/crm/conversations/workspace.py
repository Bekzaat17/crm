"""Действия панели ограничены привязанным чатом и правами сотрудника."""

from django.db import transaction

from crm.assistant import services as assistant
from crm.assistant.billing import price
from crm.assistant.serializers import run_data
from crm.core.errors import ApiError
from crm.core.phones import phone_digits
from crm.core.validation import identifier, require_version
from crm.intake.services import repeat_inquiry
from crm.organizations.models import Branch
from crm.sales import calls, pipeline, services
from crm.sales.selectors import find_lead
from crm.sales.serializers import lead_data
from crm.work import services as tasks
from crm.work.serializers import TASK_RELATED, task_data

from .models import Conversation
from .validation import clean_external_id, clean_source

EDITABLE = (
    "version",
    "stage",
    "refusal_reason",
    "queue",
    "waiting_branch_id",
    "next_contact_at",
    "contact_target",
    "language",
    "preferred_channel",
    "contact_hours",
    "urgent",
)
VISIBLE = (
    *EDITABLE,
    "id",
    "client_name",
    "title",
    "caller_name",
    "caller_relationship",
    "assignee_name",
    "stage_kind",
    "stage_label",
    "branch_id",
    "deferred_until",
    "waiting_branch_name",
    "awaiting_reply_since",
)


def options(member):
    return dict(
        company_id=str(member.organization_id),
        branch_id=str(member.branch_id or ""),
        branches=[
            dict(id=str(b.pk), name=b.name)
            for b in Branch.objects.filter(
                organization_id=member.organization_id, is_active=True
            ).order_by("name")
        ],
        stages=[
            dict(id=str(s.pk), name=s.name, kind=s.kind)
            for s in pipeline.active_stages(member.organization_id)
        ],
    )


def subset(data, names):
    return {key: data[key] for key in names if key in data}


@transaction.atomic
def workspace(context, data):
    if not context.token.workspace:
        raise ApiError("Для работы с карточкой войдите в расширение заново.", 403)
    member = context.member
    actor, org = member.user, member.organization_id
    action = data.get("action", "read")
    lead = find_lead(member, identifier(data.get("lead_id")), lock=True)
    from .tracking import server_chat

    source = clean_source(data.get("source"))
    address = clean_external_id(data.get("external_id"))
    server = server_chat(member, source, address)
    if server is False:
        chat = (
            Conversation.objects.select_for_update()
            .filter(
                organization_id=org,
                account=None,
                lead=lead,
                tracking=True,
                source=source,
                external_id=address,
            )
            .first()
        )
    elif server and str(server.pk) == str(data.get("server_chat")):
        chat = (
            Conversation.objects.select_for_update()
            .filter(pk=server.pk, lead=lead, account_id=server.account_id)
            .first()
        )
    else:
        chat = None
    if not chat:
        raise ApiError("Чат отключён или привязка изменилась. Обновите панель.", 409)
    if action != "read":
        require_version(lead, data, "Карточка изменилась. Обновите панель.")
    if action in ("analysis", "draft"):
        assistant.request_chat(
            actor,
            org,
            lead.pk,
            chat,
            action,
            data.get("credits"),
            data.get("operation"),
        )
    elif action == "repeat":
        lead = repeat_inquiry(
            member, lead.id, {"version": data["version"], "chat_id": str(chat.pk)}
        )
    elif action == "edit":
        lead = services.update_lead(actor, org, lead.id, subset(data, EDITABLE))
    elif action == "call":
        lead = calls.log_call(actor, org, lead.id, data)
    elif action == "comment":
        services.add_comment(actor, org, lead.id, data)
    elif action == "task":
        tasks.create_task(actor, org, lead.id, data)
    elif action in ("complete", "cancel", "restore"):
        task_id = identifier(data.get("task_id"))
        if not lead.follow_up_tasks.sales().filter(pk=task_id).exists():
            raise ApiError("Задача не найдена.", 404)
        update = (
            {"completed": True}
            if action == "complete"
            else {"cancelled": action == "cancel"}
        )
        tasks.update_task(
            actor, org, task_id, {"version": data.get("task_version"), **update}
        )
    elif action != "read":
        raise ApiError("Неизвестное действие.")
    pending = (
        lead.follow_up_tasks.sales()
        .filter(completed_at=None, cancelled_at=None)
        .select_related(*TASK_RELATED)
        .order_by("due_at", "pk")
    )
    if lead.contact_target == "none":
        pending = pending.exclude(kind="call")
    # WhatsApp может показывать идентификатор LID вместо номера.
    warning = ""
    if lead.contact_target in ("caller", "patient"):
        recipient = lead.caller if lead.contact_target == "caller" else lead.client
        number, _, suffix = chat.external_id.partition("@")
        if (
            chat.source != "whatsapp"
            or suffix not in ("c.us", "s.whatsapp.net")
            or not number.isdigit()
            or not recipient
            or not recipient.phone_digits
        ):
            warning = "Номер адресата не подтверждён. Уточните, кто пишет."
        elif phone_digits(number) != recipient.phone_digits:
            warning = "Номер чата не совпадает с разрешённым адресатом. Не отправляйте сообщения."
    available = assistant.availability(org)
    kinds = []
    if available.analysis:
        kinds.append("analysis")
    if (
        available.for_kind("draft").drafts
        and not warning
        and lead.contact_target != "none"
    ):
        kinds.append("draft")
    ai = {}
    for kind in kinds:
        latest = (
            lead.assistant_runs.filter(
                kind__in=["analysis", "background"] if kind == "analysis" else [kind],
                chat=chat,
            )
            .order_by("-created_at")
            .first()
        )
        try:
            amount = price(available.for_kind(kind).kit, kind)["credits"]
        except ApiError:
            continue
        if (
            latest
            and latest.status == "done"
            and (
                latest.settings_version != available.settings.version
                or lead.version != latest.applied.get("version", latest.source_version)
                or assistant.context_stamp(lead) != latest.context_stamp
            )
        ):
            latest = None
        ai[kind] = {
            "price": amount,
            "run": run_data(latest) if latest else None,
        }
    return dict(
        server_chat=str(chat.pk) if chat.account_id else None,
        assistant=ai,
        warning=warning,
        lead=subset(lead_data(lead), VISIBLE),
        tasks=[task_data(t) for t in pending[:5]],
        total=pending.count(),
        cancelled=[
            task_data(t)
            for t in lead.follow_up_tasks.sales()
            .filter(cancelled_at__isnull=False)
            .select_related(*TASK_RELATED)
            .order_by("-cancelled_at")[:3]
        ],
    )
