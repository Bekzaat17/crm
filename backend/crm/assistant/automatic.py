"""Отложенный разбор входящих. Очередь хранит только ссылки и версии."""

from datetime import timedelta
from uuid import uuid5

from django.db import transaction
from django.utils import timezone

from crm.conversations.validation import require_extension_source
from crm.core.errors import ApiError
from crm.organizations.context import get_membership
from crm.sales.models import Lead
from crm.sales.selectors import find_lead
from crm.sales.services import update_lead
from crm.work.services import create_task

from . import billing, router, services
from .chat import check_chat
from .models import AssistantSettings, ReviewRequest


def schedule(lead, chat):
    if (
        not lead.awaiting_reply_since
        or lead.contact_target == "none"
        or (chat.account_id and chat.account.provider != "waha")
    ):
        return
    cfg = (
        AssistantSettings.objects.filter(
            organization_id=lead.organization_id,
            enabled=True,
            features__background=True,
        )
        .only("version", "feature_limits", "routing")
        .first()
    )
    if (
        not cfg
        or not cfg.feature_limits.get("background")
        or router.target(cfg.routing, "background") == router.OFF
    ):
        return
    from crm.channels.greeting import GREETINGS

    msg = chat.messages.order_by("-created_at", "-pk").first()
    if (
        msg
        and msg.direction == "in"
        and msg.text.strip()
        and msg.text.strip().casefold().rstrip("!. ") not in GREETINGS
        and msg.sent_at
        and timezone.now() - timedelta(minutes=15)
        <= msg.sent_at
        <= timezone.now() + timedelta(seconds=30)
    ):
        ReviewRequest.objects.update_or_create(
            lead=lead,
            defaults=dict(
                message=msg,
                settings_version=cfg.version,
                route_version=cfg.routing.get("version", 0),
                lead_version=lead.version,
                due=timezone.now() + timedelta(seconds=90),
            ),
        )


def check(lead, actor, chat, stamp, version):
    member = get_membership(actor, lead.organization_id)
    find_lead(member, lead.pk)
    check_chat(chat, lead.pk, "background")
    if not chat.account_id:
        require_extension_source(member, chat.source)
    if (
        lead.assignee_id != member.pk
        or lead.stage.kind != "open"
        or lead.contact_target == "none"
        or lead.deferred_until
        or not lead.awaiting_reply_since
        or lead.version != version
        or not lead.branch.is_active
        or (
            chat.account_id
            and (
                chat.account.branch_id != lead.branch_id
                or not chat.account.external_id
                or chat.account.last_error
            )
        )
        or services.context_stamp(lead) != stamp
    ):
        raise ApiError("Обращение изменилось.", 409)
    msg = chat.messages.filter(pk=stamp, direction="in").first()
    if not msg:
        raise ApiError("Автоматизация приостановлена.", 409)
    return msg


@transaction.atomic
def dispatch():
    now = timezone.now()
    lead = (
        Lead.objects.select_for_update(skip_locked=True, of=("self",))
        .filter(review_request__due__lte=now)
        .order_by("review_request__due")
        .first()
    )
    if not lead:
        return False
    # При READ COMMITTED JOIN мог увидеть задание до фиксации соседнего
    # исполнителя. Повторно читаем срок после захвата блокировки обращения.
    req = (
        ReviewRequest.objects.select_for_update()
        .filter(lead=lead, due__lte=now)
        .first()
    )
    if req is None:
        return True
    recent = (
        lead.assistant_runs.filter(
            kind="background", created_at__gt=now - timedelta(minutes=15)
        )
        .order_by("-created_at")
        .first()
    )
    if recent:
        req.due = recent.created_at + timedelta(minutes=15)
        req.save(update_fields=["due"])
        return True
    try:
        with transaction.atomic():
            msg = req.message
            actor = lead.assignee.user
            org = lead.organization_id
            check(lead, actor, msg.conversation, str(msg.pk), req.lead_version)
            cfg = services.credits.lock_account(org)
            if (
                cfg.version == req.settings_version
                and cfg.routing.get("version", 0) == req.route_version
                and msg.created_at > now - timedelta(hours=1)
                and not lead.assistant_runs.filter(
                    kind__in=["analysis", "background"], context_stamp=str(msg.pk)
                ).exists()
            ):
                quote = billing.price(router.resolve(cfg, "background"), "background")[
                    "credits"
                ]
                services._enqueue(
                    actor,
                    org,
                    lead.pk,
                    "background",
                    quote=quote,
                    operation=uuid5(lead.pk, f"background:{msg.pk}"),
                    chat=msg.conversation,
                )
    except ApiError:
        # Нет права, лимита или актуального контекста. Резерв откатан.
        pass
    req.delete()
    return True


def verify(run, cfg):
    if (
        cfg.version != run.settings_version
        or run.lead.organization_id != run.organization_id
        or run.created_at < timezone.now() - timedelta(hours=1)
    ):
        raise ApiError("Авторазбор устарел.", 409)
    return check(
        run.lead, run.requested_by, run.chat, run.context_stamp, run.source_version
    )


# Полное совпадение исключает вопросы, отрицания и упоминание другого человека.
EVIDENCE = {
    "алкогольная зависимость": ("addiction", "alcohol"),
    "у меня алкогольная зависимость": ("addiction", "alcohol"),
    "алкогольге тәуелділік": ("addiction", "alcohol"),
    "у меня наркотическая зависимость": ("addiction", "drugs"),
    "у меня игровая зависимость": ("addiction", "gambling"),
    "наркотическая зависимость": ("addiction", "drugs"),
    "есірткіге тәуелділік": ("addiction", "drugs"),
    "игровая зависимость": ("addiction", "gambling"),
    "құмар ойынға тәуелділік": ("addiction", "gambling"),
    "я согласен на лечение": ("readiness", "agrees"),
    "я согласна на лечение": ("readiness", "agrees"),
    "емделуге келісемін": ("readiness", "agrees"),
    "я против лечения": ("readiness", "refuses"),
    "емделуге қарсымын": ("readiness", "refuses"),
}


@transaction.atomic
def apply_rules(run, result):
    org = run.organization_id
    actor = run.requested_by
    run.lead = Lead.objects.select_for_update().get(pk=run.lead_id)
    lead = run.lead
    cfg = services.credits.lock_account(org)
    available = services.Availability(router.pinned(run, cfg), cfg)
    available.require("background")
    msg = verify(run, cfg)
    if lead.urgent or result.get("urgent"):
        return {}, ["Срочное обращение. Нужна проверка менеджера."]
    enabled = {
        k
        for k in ("autofill", "autotask")
        if cfg.features.get(k) and available.permitted(k)
    }
    actions = []
    before = {}
    if "autofill" in enabled and not lead.caller_id and lead.contact_target != "caller":
        import re

        phrases = re.split(r"[.!\n]+", msg.text.strip().casefold().rstrip(".!"))
        evidence = [EVIDENCE.get(phrase.strip()) for phrase in phrases]
        if all(evidence) and len(dict(evidence)) == len(evidence):
            changes = {
                field: value
                for field, value in evidence
                if not getattr(lead, field) and result.get(field) == value
            }
            if changes:
                before = dict.fromkeys(changes, "")
                lead = update_lead(
                    actor, org, lead.pk, {"version": lead.version, **changes}
                )
                for field in changes:
                    actions.append(
                        "Заполнено поле «Зависимость»"
                        if field == "addiction"
                        else "Заполнено поле «Готовность»"
                    )
    record = dict(version=lead.version, before=before)
    if (
        "autotask" in enabled
        and result.get("next_step")
        and not lead.next_contact_at
        and not lead.follow_up_tasks.sales()
        .filter(completed_at=None, cancelled_at=None)
        .exists()
    ):
        task = create_task(
            actor,
            org,
            lead.pk,
            dict(
                kind="other",
                title="Проверить следующий шаг по обращению",
                due_at=(timezone.now() + timedelta(minutes=30)).isoformat(),
            ),
        )
        record.update(task_id=str(task.pk), task_version=task.version)
        actions.append("Создана задача проверить следующий шаг через 30 минут")
    return record if actions else {}, actions


def complete(run, outcome):
    try:
        run.applied, actions = apply_rules(run, outcome.result)
    except ApiError:
        from .tasks import clean_analysis

        outcome.result = clean_analysis({})
        actions = ["Контекст изменился или действие недоступно. Изменений нет."]
    outcome.result["automatic"] = actions
