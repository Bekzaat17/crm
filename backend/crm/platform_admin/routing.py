"""Настройки платформы. Никаких материалов компании и реквизитов подключения."""

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.utils import timezone

from crm.assistant import billing, router
from crm.assistant.catalog import OPENAI
from crm.assistant.models import (
    AIControl,
    AssistantRun,
    AssistantSettings,
    KnowledgeVector,
    UsageAttempt,
)
from crm.assistant.services import settings_for
from crm.core.errors import ApiError
from crm.core.http import endpoint
from crm.organizations import audit
from crm.organizations.models import Organization

from .services import require_platform_admin


def economics(p):
    # Пример короткого запроса без попаданий в кэш и без аудио.
    inputs, outputs = min(1000, p["limit"]), 500
    cost = billing.cost(p, inputs, 0, outputs)
    credits = billing.units(p, cost)
    return dict(
        input=p["inputs"],
        cached=p["cached"],
        output=p["outputs"],
        fx=p["fx"],
        multiplier=p["multiplier"],
        net_credit=p["net_credit"],
        max_input=p["limit"],
        max_output=billing.OUTPUT,
        reserve=billing.units(p, p["text"]),
        overhead=p["overhead"],
        example=dict(
            inputs=inputs,
            outputs=outputs,
            cost=cost,
            credits=credits,
            revenue=credits * p["net_credit"],
        ),
    )


def option(name):
    kit = router.profile(name)
    item = {
        "id": name,
        "model": "",
        "provider": "",
        "external": False,
        "prices": {},
        "limits": {},
    }
    if not kit:
        return item
    item.update(
        model=kit.config.model or getattr(kit, "DEFAULT_MODEL", ""),
        provider=kit.name,
        external=kit.external,
    )
    if kit.managed:
        try:
            item["limits"] = billing.profile_limits(kit, billing.policy())
        except ApiError:
            return item
    for kind in router.KINDS:
        if kind == "report" and kit.name != "openai":
            continue
        if kind == "call" and (
            not kit.config.transcribe_model
            or (kit.name != "openai" and not kit.config.transcribe_url)
        ):
            continue
        try:
            price = billing.price(kit, kind, 60 if kind == "call" else 0)
            item["prices"][kind] = price["credits"]
            if price["paid"] and "economics" not in item:
                item["economics"] = economics(price)
            if price.get("audio"):
                item["audio_minute"] = price["audio"]
        except ApiError:
            continue
    return item


def diagnostics(org):
    day = timezone.localdate()
    runs = AssistantRun.objects.filter(organization_id=org)
    today = UsageAttempt.objects.filter(day=day, run__organization_id=org)
    disputed = UsageAttempt.objects.filter(
        state__in=["unknown", "excess"], ceiling__gt=0
    )
    by_profile = today.values("profile").annotate(
        calls=Count("pk"),
        inputs=Sum("input_tokens", default=0),
        outputs=Sum("output_tokens", default=0),
        cached=Sum("cached_tokens", default=0),
        unpriced=Count("pk", filter=Q(cost__isnull=True)),
        cost=Sum("cost", default=0),
        active=Count("pk", filter=Q(state="pending")),
    )
    return dict(
        stopped=billing.policy().get("stop", False) is not False
        or AIControl.objects.filter(stopped=True).exists()
        or disputed.filter(Q(state="excess") | Q(bounded=False)).exists(),
        disputed=disputed.count(),
        blocked=list(disputed.values_list("account", flat=True).distinct()),
        waiting=runs.filter(status__in=["pending", "retry"]).count(),
        capacity=runs.filter(status="retry", last_error="capacity").count(),
        held=runs.filter(status="retry", last_error="reconciliation").count(),
        expired=runs.filter(status="sending", lease_until__lte=timezone.now()).count(),
        fallback=runs.filter(
            created_at__date=day, result__search_mode="fallback"
        ).count(),
        vectors=KnowledgeVector.objects.filter(organization_id=org).count(),
        profiles=list(by_profile),
    )


def catalog():
    options = {name: option(name) for name in [router.SYSTEM, *router.profiles()]}
    connections = [
        name for name in options if router.direct_openai(router.profile(name))
    ]
    # При нескольких ключах не меняем подключение молча после сохранения.
    for base in connections or [router.SYSTEM]:
        for version, spec in OPENAI.items():
            if any(
                item["provider"] == "openai"
                and item["model"] in (version, spec.snapshot)
                and item["prices"]
                and ("call" in item["prices"] or "call" not in options[base]["prices"])
                for item in options.values()
                if "@" not in item["id"]
            ):
                continue
            route = f"{base}@{version}"
            item = option(route)
            item.update(
                connection=base,
                version=version,
                model=spec.snapshot,
                external=True,
                provider="openai",
            )
            if not connections:
                item["warning"] = "Нужно подключение OpenAI на сервере"
            elif not item["prices"]:
                item["warning"] = "Проверьте тариф, срок действия и лимит на запрос"
            options[route] = item
    return options


def validate(data, current, options):
    version = current.get("version", 0)
    if type(data.get("version")) is not int or data["version"] != version:
        raise ApiError("Маршруты изменились. Откройте настройки заново.", 409)
    default = data.get("default")
    overrides = data.get("overrides")
    limits = data.get("limits")
    stop = data.get("stop")
    if (
        not isinstance(default, str)
        or not isinstance(overrides, dict)
        or not isinstance(limits, dict)
        or type(stop) is not bool
        or set(overrides) - router.KINDS.keys()
        or set(limits) - ({*router.KINDS, "company"})
        or any(type(n) is not int or not 0 <= n <= 1000000 for n in limits.values())
    ):
        raise ApiError("Проверьте профили и месячные лимиты.")
    for kind, name in {"default": default, **overrides}.items():
        if not isinstance(name, str):
            raise ApiError("Проверьте имя профиля.")
        if name == router.OFF:
            continue
        old = (
            current.get("default", router.SYSTEM)
            if kind == "default"
            else current.get("overrides", {}).get(kind)
        )
        if name == old:
            continue
        item = options.get(name, {})
        # Каталог разрешает заранее сохранить выбор. Вызов всё равно проходит
        # через проверку подключения, согласия, цены и резерва в billing.
        if item.get("version"):
            continue
        prices = item.get("prices", {})
        if not prices or (kind != "default" and kind not in prices):
            raise ApiError(
                "Профиль недоступен для выбранной операции. Проверьте тариф и настройки."
            )
    return dict(
        default=default,
        overrides=overrides,
        limits=limits,
        stop=stop,
        version=version + 1,
    )


@transaction.atomic
def change(org, actor, data, options):
    cfg, _ = AssistantSettings.objects.select_for_update().get_or_create(
        organization_id=org
    )
    updated = validate(data, cfg.routing, options)
    epochs = cfg.routing.get("epochs", {}).copy()
    for kind in router.KINDS:
        if (
            router.target(updated, kind) != router.target(cfg.routing, kind)
            or router.target(updated, kind) == router.OFF
            or any(updated["limits"].get(k) == 0 for k in ("company", kind))
        ):
            epochs[kind] = updated["version"]
    cfg.routing = {**updated, "epochs": epochs}
    cfg.save(update_fields=["routing"])
    audit.record(org, actor, "assistant.routing", cfg.routing["version"])
    return cfg


@endpoint(["GET", "POST"], authenticated=True)
def routes(request, organization_id):
    require_platform_admin(request.user)
    if not Organization.objects.filter(pk=organization_id).exists():
        raise ApiError("Компания не найдена.", 404)
    options = catalog()
    cfg = (
        change(organization_id, request.user, request.payload, options)
        if request.method == "POST"
        else settings_for(organization_id)
    )
    return JsonResponse(
        dict(
            config={
                "version": 0,
                "default": router.SYSTEM,
                "overrides": {},
                "limits": {},
                "stop": False,
                **cfg.routing,
            },
            profiles=list(options.values()),
            catalog=[
                dict(name=name, snapshot=spec.snapshot, **spec.rates())
                for name, spec in OPENAI.items()
            ],
            minimum_multiplier=billing.MIN_MULTIPLIER,
            kinds=router.KINDS,
            consent=cfg.allow_external,
            health=diagnostics(organization_id),
        ),
        headers={"Cache-Control": "no-store"},
    )
