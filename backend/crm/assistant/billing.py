"""Цены API в микродолларах, резерв и расходы в миллионных долях тенге."""

import json
from datetime import date

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from crm.core.errors import ApiError

from .models import AIControl, AssistantRun, UsageAttempt

FEATURES = {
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
OUTPUT = 1800
MILLION = 1_000_000


def ceildiv(a, b):
    return (a + b - 1) // b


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


def grants(org, kit):
    config = policy()
    defaults = (
        sorted(FEATURES - {"report", "translate"})
        if kit and not kit.external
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


def price(kit, kind, seconds=0):
    from .credits import TARIFFS
    from .services import configured_kit

    kit = kit or configured_kit()
    if not kit or not kit.external:
        return {"credits": TARIFFS[kind].cost, "paid": False}
    cfg = policy()
    model = kit.config.model or getattr(kit, "DEFAULT_MODEL", "")
    try:
        if (
            cfg.get("stop", False) is not False
            or date.fromisoformat(cfg["valid_until"]) < timezone.localdate()
        ):
            denied()
        rates = cfg["rates"][kit.name + "/" + model]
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
        if p["multiplier"] < 3 or p["net_credit"] > 2999666 or not kit.config.api_key:
            denied()
        p.update(
            paid=True,
            provider=kit.name,
            model=model,
            inputs=positive(rates["input"]),
            outputs=positive(rates["output"]),
            limit=positive(rates["max_input"]),
            cached=positive(rates.get("cached", rates["input"])),
            trial_cap=cfg.get("trial_cap", 0),
            speech="",
            minute=0,
        )
        p["snapshots"] = rates.get("snapshots", [])
        if not isinstance(p["snapshots"], list) or not all(
            isinstance(name, str) and name for name in p["snapshots"]
        ):
            denied()
        if (
            p["cached"] > p["inputs"]
            or type(p["trial_cap"]) is not int
            or p["trial_cap"] < 0
        ):
            denied()
        if kind == "call":
            p["speech"] = kit.config.transcribe_model
            p["minute"] = positive(cfg["minutes"][p["speech"]])
            if not 0 < seconds <= 1800:
                denied()
        p["text"] = cost(p, p["limit"], 0, OUTPUT)
        p["audio"] = p["fx"] * p["minute"] * ceildiv(seconds, 60)
        if p["text"] + p["audio"] > p["call_cap"]:
            denied()
        p["credits"] = units(p, p["text"] + p["audio"])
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
    )


def units(p, amount):
    return ceildiv(amount * p["multiplier"], p["net_credit"])


def exposure(rows):
    return rows.aggregate(amount=Sum(Coalesce("cost", "ceiling"), default=0))["amount"]


def control():
    return AIControl.objects.select_for_update().get_or_create(pk=1)[0]


@transaction.atomic
def begin(job, stage, model):
    from .credits import lock_account
    from .services import Availability, configured_kit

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
    kit = configured_kit()
    Availability(kit, account).require(current.kind)
    p = current.pricing
    if (
        not p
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
    used = snapshot(current.organization_id, current.requested_by_id, held.period)[
        "used"
    ]
    if any(
        used[k] > getattr(account, k + "_limit")
        for k in ("company", "employee", held.agent)
    ):
        denied()
    if current.kind in account.feature_limits:
        from .models import CreditEntry

        net = CreditEntry.objects.filter(
            organization_id=current.organization_id,
            period=held.period,
            run__kind=current.kind,
            kind__in=["hold", "return"],
        ).aggregate(total=Sum("amount", default=0))["total"]
        if -net > account.feature_limits[current.kind]:
            denied()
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
        if (
            rows.filter(state__in=["unknown", "excess"]).exists()
            or rows.filter(state="pending").count() >= p["parallel"]
        ):
            denied()
        today = rows.filter(Q(day=day) | Q(state="pending"))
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
        if trial and (
            current.kind == "call"
            or exposure(rows.filter(trial=True)) + ceiling > p["trial_cap"]
        ):
            denied()
    return UsageAttempt.objects.create(
        run=current,
        stage=stage,
        attempt=current.attempts,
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
