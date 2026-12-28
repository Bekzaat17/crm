"""Цены API в микродолларах, резерв и расходы в миллионных долях тенге."""

import json
import re
from datetime import date

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from crm.core.errors import ApiError

from . import catalog, router
from .models import AIControl, AssistantRun, UsageAttempt

FEATURES = {
    "background",
    "autofill",
    "autotask",
    "knowledge",
    "semantic",
    "analysis",
    "call",
    "draft",
    "fill",
    "quality",
    "summary",
    "report",
    "translate",
    "auto",
}
MIN_MULTIPLIER = 3
OUTPUT = 1800
MILLION = 1_000_000


def ceildiv(a, b):
    return (a + b - 1) // b


class Waiting(ApiError):
    def __init__(self, reason="capacity"):
        self.reason = reason
        super().__init__("Запрос ожидает свободного ресурса или сверки.", 429)


def denied():
    raise ApiError(
        "Платный ИИ остановлен. Проверьте тариф, доступ и денежные лимиты.", 409
    )


def policy():
    try:
        data = json.loads(settings.AI_POLICY)
        if not isinstance(data, dict):
            denied()
        return data
    except ValueError:
        denied()


def disputed_attempts():
    return UsageAttempt.objects.filter(state__in=["unknown", "excess"], ceiling__gt=0)


def globally_stopped():
    return (
        policy().get("stop", False) is not False
        or AIControl.objects.filter(stopped=True).exists()
        or disputed_attempts().filter(Q(state="excess") | Q(bounded=False)).exists()
    )


def grants(org, kit):
    config = policy()
    defaults = (
        sorted(FEATURES - {"report", "translate"})
        if kit and not kit.metered
        else ["auto"]
    )
    allowed = config.get("organizations", {})
    if not isinstance(allowed, dict):
        denied()
    names = allowed.get(str(org), defaults)
    if not isinstance(names, list) or not all(isinstance(v, str) for v in names):
        denied()
    return FEATURES.intersection(names)


def positive(value):
    if type(value) is not int or not 0 < value <= 10**12:
        denied()
    return value


def profile_limits(kit, cfg):
    try:
        limits = cfg["profiles"][kit.profile]
        if limits.get("stop", False) is not False:
            denied()
        return {
            key: positive(limits[key]) for key in ("day_cap", "month_cap", "parallel")
        }
    except (KeyError, TypeError, AttributeError):
        denied()


def price(kit, kind, seconds=0):
    from .credits import TARIFFS

    if not kit:
        denied()
    stamp = dict(profile=kit.profile, fingerprint=router.fingerprint(kit))
    if hasattr(kit, "route"):
        stamp["route"] = kit.route
    if policy().get("stop", False) is not False or (
        settings.AI_COMMERCIAL and not kit.managed
    ):
        denied()
    if not kit.metered:
        return dict(credits=TARIFFS[kind].cost, paid=False, **stamp)
    cfg = policy()
    model = kit.config.model or getattr(kit, "DEFAULT_MODEL", "")
    try:
        if (
            cfg.get("stop", False) is not False
            or date.fromisoformat(cfg["valid_until"]) < timezone.localdate()
        ):
            denied()
        profile = cfg["profiles"][kit.profile] if kit.managed else {}
        if "models" in profile:
            models = profile["models"]
            if not isinstance(models, list) or model not in models:
                denied()
        account = profile.get("account", "legacy")
        if not isinstance(account, str) or not re.fullmatch(
            "[a-z0-9][a-z0-9_-]{0,47}", account
        ):
            denied()
        rate = profile.get("rate", kit.name + "/" + model)
        standard = catalog.standard(model) if kit.name == "openai" else None
        if "route" in stamp:
            # Не применять цену исходной модели к другой версии.
            key = "openai/" + model
            alias = "openai/" + kit.route.split("@", 1)[1]
            rates_by_model = cfg.get("rates", {})
            rate = next(
                (k for k in (key, alias) if k in rates_by_model), "openai-standard"
            )
        if rate == "openai-standard":
            if (
                not standard
                or model != standard.snapshot
                or not router.direct_openai(kit)
            ):
                denied()
            rates = dict(**standard.rates(), max_input=16000)
        else:
            rates = cfg["rates"][rate]
        p = {
            key: positive(cfg[key])
            for key in (
                "fx",
                "net_credit",
                "day_cap",
                "call_cap",
                "parallel",
                "multiplier",
                "company_day",
                "dialog_day",
            )
        }
        if (
            p["multiplier"] < MIN_MULTIPLIER
            or p["net_credit"] > 2999666
            or (kit.external and not kit.config.api_key)
        ):
            denied()
        if kit.managed:
            profile_limits(kit, cfg)
        p.update(
            **stamp,
            paid=True,
            account=account,
            bounded=profile.get("bounded") is True and account != "legacy",
            overhead=positive(profile["overhead"]) if "overhead" in profile else 0,
            provider=kit.name,
            model=model,
            inputs=positive(rates["input"]),
            outputs=positive(rates["output"]),
            limit=positive(rates["max_input"]),
            cached=positive(rates.get("cached", rates["input"])),
            trial_cap=0,
            speech="",
            minute=0,
        )
        p["snapshots"] = rates.get("snapshots", [])
        if not isinstance(p["snapshots"], list) or not all(
            isinstance(name, str) and name for name in p["snapshots"]
        ):
            denied()
        if p["cached"] > p["inputs"]:
            denied()
        if standard and (
            p["inputs"] < standard.input
            or p["cached"] < standard.cached
            or p["outputs"] < standard.output
            or any(name != standard.snapshot for name in p["snapshots"])
            or p["limit"] > 100_000
        ):
            denied()
        if kind == "call":
            p["speech"] = kit.config.transcribe_model
            p["minute"] = positive(cfg["minutes"][p["speech"]])
            if (
                p["speech"] == "whisper-1"
                and router.direct_openai(kit)
                and not kit.config.transcribe_url
                and p["minute"] < catalog.WHISPER_MINUTE
            ):
                denied()
            if not 0 < seconds <= 1800:
                denied()
        p["text"] = cost(p, p["limit"], 0, OUTPUT)
        p["audio"] = p["fx"] * p["minute"] * ceildiv(seconds, 60)
        if p["text"] + p["audio"] > p["call_cap"]:
            denied()
        p["credits"] = units(p, p["text"] + p["audio"])
        if p["credits"] > 1_000_000:
            denied()
        return p
    except (KeyError, TypeError, ValueError, AttributeError):
        denied()


def cost(p, inputs, cached, outputs):
    return ceildiv(
        (
            (inputs - cached) * p["inputs"]
            + cached * p["cached"]
            + outputs * p["outputs"]
        )
        * p["fx"],
        MILLION,
    ) + p.get("overhead", 0)


def units(p, amount):
    return ceildiv(amount * p["multiplier"], p["net_credit"])


def exposure(rows):
    return rows.aggregate(amount=Sum(Coalesce("cost", "ceiling"), default=0))["amount"]


def control():
    return AIControl.objects.select_for_update().get_or_create(pk=1)[0]


def check_capacity(kit, pricing):
    # Быстрая проверка до подготовки досье. Окончательное решение под AIControl.
    if not pricing.get("paid"):
        return
    pending = UsageAttempt.objects.filter(state="pending", ceiling__gt=0)
    if (
        kit.managed
        and pending.filter(profile=kit.profile).count()
        >= profile_limits(kit, policy())["parallel"]
    ):
        raise Waiting()
    if pending.count() >= pricing["parallel"]:
        raise Waiting()


@transaction.atomic
def begin(job, stage, model):
    from .credits import lock_account
    from .services import Availability

    current = AssistantRun.objects.select_for_update().get(pk=job.pk)
    if (
        not current.lease_until
        or current.lease_until <= timezone.now()
        or current.lease_id != job.lease_id
        or current.status != "sending"
        or not current.credits
        or not current.entries.filter(kind="hold", amount=-current.credits).exists()
        or current.entries.exclude(kind="hold").exists()
    ):
        denied()
    account = lock_account(current.organization_id)
    kit = router.pinned(current, account)
    Availability(kit, account).require(current.kind)
    if current.kind == "background":
        from .automatic import verify

        verify(current, account)
    if current.settings_version and current.settings_version != account.version:
        denied()
    if current.lead_id:
        from crm.organizations.context import get_membership
        from crm.sales.selectors import find_lead

        from .services import context_stamp

        lead = find_lead(
            get_membership(current.requested_by, current.organization_id),
            current.lead_id,
        )
        if current.chat_id:
            from .chat import check_chat

            check_chat(current.chat, current.lead_id, current.kind)
        if (
            lead.version != current.source_version
            or context_stamp(lead) != current.context_stamp
        ):
            raise ApiError("Данные обращения изменились.", 409)
    p = current.pricing
    if (
        not p
        or current.credits != p.get("credits")
        or (p.get("paid") and p.get("trial") is not False)
        or price(kit, current.kind, current.seconds)
        != {k: v for k, v in p.items() if k != "trial"}
        or not min(
            account.company_limit,
            account.employee_limit,
            account.consultant_limit
            if current.kind == "draft"
            else account.manager_limit,
            account.feature_limits.get(current.kind, 1),
        )
    ):
        denied()
    from .credits import snapshot

    held = current.entries.get(kind="hold")
    if held.period != timezone.localdate().replace(day=1):
        denied()
    used = snapshot(current.organization_id, current.requested_by_id, held.period)[
        "used"
    ]
    if any(
        used[k] > getattr(account, k + "_limit")
        for k in ("company", "employee", held.agent)
    ):
        denied()
    if current.kind in account.feature_limits or current.kind in account.routing.get(
        "limits", {}
    ):
        from .models import CreditEntry

        net = CreditEntry.objects.filter(
            organization_id=current.organization_id,
            period=held.period,
            run__kind=current.kind,
            kind__in=["hold", "return"],
        ).aggregate(total=Sum("amount", default=0))["total"]
        if -net > account.feature_limits.get(current.kind, 1000000):
            denied()
    else:
        net = 0
    router.check_limits(account, current.kind, used["company"], -net)
    if control().stopped:
        denied()
    day = timezone.localdate()
    paid = p["paid"]
    trial = p.get("trial", False)
    ceiling = 0
    if paid:
        if current.usage.filter(stage=stage).exists() or model != (
            p["speech"] if stage == "speech" else p["model"]
        ):
            denied()
        ceiling = p["audio" if stage == "speech" else "text"]
        rows = UsageAttempt.objects.filter(ceiling__gt=0)
        if rows.filter(state="excess").exists():
            denied()
        if rows.filter(
            Q(bounded=False) | Q(account=p["account"]), state="unknown"
        ).exists():
            raise Waiting("reconciliation")
        if rows.filter(state="pending").count() >= p["parallel"]:
            raise Waiting()
        unsettled = Q(state__in=["pending", "unknown"])
        today = rows.filter(Q(day=day) | unsettled)
        if kit.managed:
            limits = profile_limits(kit, policy())
            own = rows.filter(profile=kit.profile)
            month = own.filter(Q(day__gte=day.replace(day=1)) | unsettled)
            if own.filter(state="pending").count() >= limits["parallel"]:
                raise Waiting()
            if (
                exposure(today.filter(profile=kit.profile)) + ceiling
                > limits["day_cap"]
                or exposure(month) + ceiling > limits["month_cap"]
            ):
                denied()
        company = today.filter(run__organization_id=job.organization_id)
        if (
            exposure(today) + ceiling > p["day_cap"]
            or exposure(company) + ceiling > p["company_day"]
        ):
            denied()
        if (
            current.lead_id
            and exposure(company.filter(run__lead_id=current.lead_id)) + ceiling
            > p["dialog_day"]
        ):
            denied()
    return UsageAttempt.objects.create(
        run=current,
        stage=stage,
        attempt=current.attempts,
        profile=kit.profile,
        account=p.get("account", "legacy"),
        bounded=p.get("bounded", False),
        provider=kit.name,
        model=model,
        ceiling=ceiling,
        trial=trial,
        day=day,
        seconds=current.seconds if stage == "speech" else 0,
    )


@transaction.atomic
def finish(row, adapter, failed):
    row = UsageAttempt.objects.select_for_update().select_related("run").get(pk=row.pk)
    if row.state != "pending":
        denied()
    p = row.run.pricing
    usage = getattr(adapter, "usage", None)
    row.request_id = str(getattr(adapter, "request_id", "") or "")[:200]
    if not row.request_id and p["paid"] and p["provider"] == "ollama":
        row.request_id = f"local-{row.pk}"
    row.state = "error" if failed else "done"
    if not p["paid"]:
        row.cost = 0
    if row.stage == "speech":
        if p["paid"] and getattr(adapter, "received", False):
            row.cost = row.ceiling
    elif (
        isinstance(usage, (tuple, list))
        and len(usage) == 3
        and all(type(n) is int and 0 <= n <= 1_000_000_000 for n in usage)
        and usage[1] <= usage[0]
        and usage[0] > 0
    ):
        row.input_tokens, row.cached_tokens, row.output_tokens = usage
        if p["paid"]:
            actual = getattr(adapter, "actual_model", row.model)
            if actual == p["model"] or actual in p["snapshots"]:
                row.cost = cost(p, *usage)
            if isinstance(actual, str) and actual:
                row.model = actual[: UsageAttempt._meta.get_field("model").max_length]
    if row.cost is None:
        # Неизвестная модель может иметь другой тариф и верхнюю границу.
        if row.stage == "text" and getattr(
            adapter, "actual_model", p.get("model")
        ) not in [p.get("model"), *p.get("snapshots", [])]:
            row.bounded = False
        row.state = "unknown"
    elif row.cost > row.ceiling:
        row.state = "excess"
    row.save()
    return row.state


def invoke(job, stage, adapter, *args):
    if stage == "text" and job.pricing.get("paid"):
        # Верхняя граница по байтам UTF-8, включая схему и запас на обрамление.
        size = sum(
            len(
                (
                    s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
                ).encode()
            )
            for s in args
        )
        if size + 1024 > job.pricing["limit"]:
            raise ApiError("Слишком длинный контекст для текущего тарифа.", 409)
    row = begin(job, stage, adapter.model)
    try:
        result = (
            adapter.transcribe(*args)
            if stage == "speech"
            else adapter.complete_json(*args)
        )
    except Exception:
        finish(row, adapter, True)
        raise
    if finish(row, adapter, False) in ("unknown", "excess"):
        denied()
    return result
