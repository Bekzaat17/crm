"""Подписанный серверный вебхук отчётов. Ответ и входной текст в CRM не хранятся."""

import hmac
import json
import time
from uuid import UUID, uuid5

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from crm.core.errors import ApiError
from crm.core.http import endpoint
from crm.core.outbox import take_lease
from crm.organizations.models import Membership

from . import billing, credits, router
from .models import AssistantRun
from .reports import report_prompt
from .services import Availability, settings_for
from .worker import queue


def identity(request):
    try:
        org = UUID(request.headers["X-Center"])
        config = json.loads(settings.AI_BRIDGE_KEYS)[str(org)]
        key = config["key"]
        if len(key) < 32 or abs(time.time() - int(request.headers["X-Time"])) > 120:
            raise ValueError
        signed = f"{org}.{request.headers['X-Time']}.".encode() + request.body
        if not hmac.compare_digest(
            hmac.digest(key.encode(), signed, "sha256").hex(),
            request.headers["X-Signature"],
        ):
            raise ValueError
        actor = (
            Membership.objects.select_related("user")
            .get(
                organization_id=org,
                user_id=UUID(config["actor"]),
                is_active=True,
                user__is_active=True,
            )
            .user
        )
        return org, actor
    except (KeyError, AttributeError, ValueError, TypeError, Membership.DoesNotExist):
        raise ApiError("Доступ к отчётам закрыт.", 403) from None


@transaction.atomic
def reserve(org, actor, kit, kind, operation):
    cfg = credits.lock_account(org)
    selected = router.resolve(cfg, kind)
    if (
        not selected
        or not kit
        or kit.profile != selected.profile
        or router.fingerprint(kit) != router.fingerprint(selected)
    ):
        raise ApiError("Профиль отчётов изменён.", 409)
    Availability(kit, cfg).require(kind)
    if (
        kit.name != "openai"
        or AssistantRun.objects.filter(operation=operation).exists()
    ):
        raise ApiError("Операция недоступна или уже принята.", 409)
    pricing = billing.price(kit, kind)
    job = AssistantRun(
        organization_id=org,
        kind=kind,
        operation=operation,
        requested_by=actor,
        pricing=pricing,
        credits=pricing["credits"],
        attempts=1,
    )
    take_lease(job, 900)
    job.save()
    credits.reserve(job, cfg)
    return job


@csrf_exempt
@endpoint(["POST"])
def report(request):
    org, actor = identity(request)
    kind = request.payload.get("kind")
    text = request.payload.get("prompt")
    if (
        request.payload.get("projection") != "metrics-v1"
        or kind != "report"
        or not isinstance(text, str)
        or not 0 < len(text) <= 60000
    ):
        raise ApiError("Проверьте параметры отчёта.")
    try:
        operation = uuid5(org, str(UUID(str(request.payload.get("operation")))))
    except ValueError:
        raise ApiError("Нужен идентификатор операции.")
    kit = router.resolve(settings_for(org), kind)
    prompt = report_prompt(text)
    job = reserve(org, actor, kit, kind, operation)
    try:
        result = billing.invoke(
            job,
            "text",
            kit.text_model(),
            "Верни только JSON для отчёта. Не добавляй персональные данные.",
            prompt,
            None,
        )
    except Exception:
        queue.fail(job, "report_failed", False)
        raise ApiError("Не удалось получить отчёт.", 502) from None
    queue.finish(job, "done")
    return JsonResponse(result)
