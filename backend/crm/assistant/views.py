from datetime import date

from django.db.models import Q, Sum
from django.http import JsonResponse
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.http import endpoint
from crm.organizations.context import get_membership
from crm.organizations.models import Branch
from crm.organizations.permissions import Perm, can

from . import actions, semantic, services
from .models import AssistantRun, CreditEntry, UsageAttempt
from .serializers import availability_data, budget_data, run_data


@endpoint(["GET", "POST"], authenticated=True)
def assistant_settings(request, organization_id):
    if request.method == "POST":
        services.update_settings(request.user, organization_id, request.payload)
    member = get_membership(request.user, organization_id)
    available = services.availability(organization_id)
    return JsonResponse(
        {
            **availability_data(available),
            **(
                {
                    "semantic_installed": semantic.installed(),
                    "knowledge": available.settings.knowledge,
                    "branches": list(
                        Branch.objects.filter(
                            organization_id=organization_id, is_active=True
                        ).values("id", "name")
                    ),
                }
                if can(member, Perm.MANAGE_AI) and request.GET.get("history") == "1"
                else {}
            ),
            "budget": budget_data(
                organization_id,
                request.user.pk,
                available.settings,
                can(member, Perm.MANAGE_AI) and request.GET.get("history") == "1",
            ),
        }
    )


@endpoint(["GET"], authenticated=True)
def lead_runs(request, organization_id, lead_id):
    runs = services.lead_runs(request.user, organization_id, lead_id)
    contact = bool(runs and actions.contacted_stage(runs[0].lead))
    return JsonResponse(
        {"items": [{**run_data(r), "contacted": contact} for r in runs]}
    )


@endpoint(["POST"], authenticated=True)
def analyze_lead(request, organization_id, lead_id):
    run = services.request_analysis(
        request.user,
        organization_id,
        lead_id,
        request.payload.get("kind", "analysis"),
        request.payload.get("credits"),
        request.payload.get("operation"),
    )
    return JsonResponse(run_data(run), status=201)


@endpoint(["POST"], authenticated=True, multipart=True)
def analyze_call(request, organization_id, lead_id):
    from crm.sales.selectors import find_lead

    from .billing import price

    member = get_membership(request.user, organization_id)
    find_lead(member, lead_id)
    available = services.availability(organization_id, "call")
    available.require("call")
    upload = request.FILES.get("audio")
    if available.kit.metered:
        name, content, seconds = services._audio(upload, available.kit)
        quote = price(available.kit, "call", seconds)
        if request.POST.get("quote") == "1":
            return JsonResponse({"credits": quote["credits"], "seconds": seconds})
        if request.POST.get("max_credits") != str(quote["credits"]):
            raise ApiError("Подтвердите стоимость записи.", 409)
        from django.db import transaction

        with transaction.atomic():
            run = services._enqueue(
                request.user,
                organization_id,
                lead_id,
                "call",
                operation=request.POST.get("operation"),
                quote=quote["credits"],
                audio_name=name,
                audio=content,
                seconds=seconds,
            )
            if run.credits != quote["credits"]:
                raise ApiError("Тариф изменился.", 409)
    else:
        run = services.request_call_analysis(
            request.user, organization_id, lead_id, upload
        )
    return JsonResponse(run_data(run), status=201)


@endpoint(["POST"], authenticated=True)
def apply_run(request, organization_id, lead_id, run_id):
    run = actions.apply(request.user, organization_id, lead_id, run_id, request.payload)
    return JsonResponse(run_data(run))


@endpoint(["GET"], authenticated=True)
def usage(request, organization_id):
    from uuid import UUID

    get_membership(request.user, organization_id, Perm.VIEW_ALL_LEADS)
    try:
        period = date.fromisoformat(
            request.GET.get("month", timezone.localdate().strftime("%Y-%m")) + "-01"
        )
        page = int(request.GET.get("page", "1"))
        if not 1 <= page <= 100000 or period.year > 9998:
            raise ValueError
        employee = (
            UUID(request.GET["employee"]) if request.GET.get("employee") else None
        )
    except (ValueError, OverflowError):
        raise ApiError("Проверьте месяц, сотрудника и страницу.")
    kind = request.GET.get("kind")
    if kind and kind not in AssistantRun.Kind.values:
        raise ApiError("Неизвестная функция.")
    runs = AssistantRun.objects.filter(
        organization_id=organization_id, entries__period=period, entries__kind="hold"
    )
    people = list(
        runs.order_by("requested_by__name")
        .values_list("requested_by_id", "requested_by__name")
        .distinct()
    )
    if employee:
        runs = runs.filter(requested_by_id=employee)
    if kind:
        runs = runs.filter(kind=kind)
    attempts = UsageAttempt.objects.filter(run__in=runs)
    totals = attempts.aggregate(
        **{
            name: Sum(name, default=0)
            for name in ("input_tokens", "output_tokens", "cached_tokens", "seconds")
        }
    )
    rows = CreditEntry.objects.filter(organization_id=organization_id, run__in=runs)
    closed = rows.filter(kind="spend").values("run_id")
    totals.update(
        rows.aggregate(
            net=Sum("amount", default=0),
            returned=Sum("amount", filter=Q(kind="return"), default=0),
        )
    )
    totals["spent"] = -rows.filter(run_id__in=closed).aggregate(
        n=Sum("amount", default=0)
    )["n"]
    totals["held"] = -totals.pop("net") - totals["spent"]
    items = []
    for run in (
        runs.select_related("requested_by")
        .prefetch_related("usage", "entries")
        .order_by("-created_at", "-id")[(page - 1) * 25 : page * 25]
    ):
        entries = list(run.entries.all())
        parts = list(run.usage.all())
        net = -sum(e.amount for e in entries)
        spent = net if any(e.kind == "spend" for e in entries) else 0
        items.append(
            dict(
                id=run.pk,
                at=run.created_at,
                feature=run.get_kind_display(),
                profile=run.pricing.get("profile", "system"),
                actor=run.requested_by.name,
                status="На сверке"
                if any(a.state in ("unknown", "excess") for a in parts)
                else run.get_status_display(),
                spent=spent,
                held=net - spent,
                returned=run.credits - net,
                parts=[
                    dict(
                        stage="Распознавание" if a.stage == "speech" else "Текст",
                        model=a.model,
                        attempt=a.attempt,
                        inputs=a.input_tokens,
                        cached=a.cached_tokens,
                        outputs=a.output_tokens,
                        seconds=a.seconds,
                        state=a.state,
                    )
                    for a in sorted(parts, key=lambda x: x.pk)
                ],
            )
        )
    response = JsonResponse(
        dict(
            month=period.strftime("%Y-%m"),
            people=people,
            kinds=AssistantRun.Kind.choices,
            items=items,
            totals=totals,
            count=runs.count(),
        )
    )
    response["Cache-Control"] = "private, no-store"
    return response


@endpoint(["GET", "POST"], authenticated=True)
def summary(request, organization_id):
    get_membership(request.user, organization_id, Perm.MANAGE_AI)
    run = (
        services.summary(
            request.user,
            organization_id,
            request.payload.get("credits"),
            request.payload.get("operation"),
        )
        if request.method == "POST"
        else AssistantRun.objects.filter(
            organization_id=organization_id, kind="summary"
        )
        .order_by("-created_at")
        .first()
    )
    return JsonResponse({"run": run_data(run) if run else None})


@endpoint(["GET", "POST"], authenticated=True)
def draft(request, organization_id, chat_id):
    from crm.conversations.models import Conversation
    from crm.sales.selectors import find_lead

    from .chat import check_chat

    member = get_membership(request.user, organization_id)
    chat = (
        Conversation.objects.select_related("lead", "account")
        .filter(pk=chat_id, organization_id=organization_id, account__provider="waha")
        .first()
    )
    if not chat:
        raise ApiError("Чат недоступен.", 404)
    lead = find_lead(member, chat.lead_id)
    services.availability(organization_id, "draft").require("draft")
    check_chat(chat, lead.pk, "draft")
    if request.method == "POST":
        from django.db import transaction

        with transaction.atomic():
            run = services.request_chat(
                request.user,
                organization_id,
                lead.pk,
                chat,
                "draft",
                request.payload.get("credits"),
                request.payload.get("operation"),
            )
            if (
                run.requested_by_id != request.user.pk
                or request.payload.get("credits") != run.credits
            ):
                raise ApiError(
                    "Задача занята или изменился тариф. Обновите страницу.", 409
                )
        return JsonResponse({"id": str(run.pk)}, status=201)
    from crm.core.validation import identifier

    run = AssistantRun.objects.filter(
        pk=identifier(request.GET.get("run")),
        organization_id=organization_id,
        lead=lead,
        chat=chat,
        requested_by=request.user,
        kind="draft",
    ).first()
    if not run:
        raise ApiError("Черновик недоступен.", 404)
    if (
        run.settings_version != services.settings_for(organization_id).version
        or run.context_stamp != services.context_stamp(lead)
        or lead.version != run.source_version
    ):
        raise ApiError(
            "Переписка или карточка изменилась. Проверьте последние сообщения.", 409
        )
    response = JsonResponse(
        {
            "status": run.status,
            "sources": run.result.get("sources", []),
            "search_mode": run.result.get("search_mode", "off"),
            "reason": run.last_error,
            "text": run.result.get("draft", "") if run.status == "done" else "",
        }
    )
    response["Cache-Control"] = "private, no-store"
    return response
