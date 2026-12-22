"""Единый журнал. Вход в расход сериализуется по настройкам компании."""

from dataclasses import dataclass

from django.db import models, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from crm.core.errors import ApiError

from .models import AssistantRun, AssistantSettings, CreditEntry

Kind = CreditEntry.Kind
TRIAL = 100
PACKS = (1000, 3000, 10000, 30000)
LIMITS = ("company_limit", "manager_limit", "consultant_limit", "employee_limit")


@dataclass(frozen=True)
class Tariff:
    agent: str
    cost: int


TARIFFS = {
    **{
        kind: Tariff("manager", 1)
        for kind in ("background", "quality", "summary", "report", "translate")
    },
    AssistantRun.Kind.ANALYSIS: Tariff("manager", 1),
    AssistantRun.Kind.CALL: Tariff("manager", 10),
    AssistantRun.Kind.DRAFT: Tariff("consultant", 1),
}


def month():
    return timezone.localdate().replace(day=1)


def lock_account(org):
    settings, _ = AssistantSettings.objects.select_for_update().get_or_create(
        organization_id=org
    )
    CreditEntry.objects.get_or_create(
        organization_id=org,
        reference="trial",
        defaults=dict(amount=TRIAL, kind=Kind.TRIAL, period=month()),
    )
    return settings


def snapshot(org, user_id, period=None):
    consumed = Q(period=period or month(), kind__in=[Kind.HOLD, Kind.RETURN])

    def used(**filters):
        return Sum("amount", filter=consumed & Q(**filters), default=0)

    totals = CreditEntry.objects.filter(organization_id=org).aggregate(
        balance=Sum("amount", default=TRIAL),
        company=used(),
        manager=used(agent="manager"),
        consultant=used(agent="consultant"),
        employee=used(run__requested_by_id=user_id),
    )
    return {
        "balance": totals.pop("balance"),
        "used": {k: -v for k, v in totals.items()},
    }


def reserve(run, settings):
    tariff = TARIFFS[run.kind]
    tariff = Tariff(tariff.agent, run.credits)
    period = month()
    used = CreditEntry.objects.filter(
        organization_id=run.organization_id,
        period=period,
        run__kind=run.kind,
        kind__in=[Kind.HOLD, Kind.RETURN],
    ).aggregate(n=Sum("amount", default=0))["n"]
    if tariff.cost - used > settings.feature_limits.get(run.kind, 1000000):
        raise ApiError("Исчерпан лимит функции.", 409)
    state = snapshot(run.organization_id, run.requested_by_id, period)
    from .router import check_limits

    check_limits(
        settings, run.kind, state["used"]["company"] + tariff.cost, tariff.cost - used
    )
    if run.pricing.get("paid"):
        # Пробную часть считаем отдельно даже при смешанном остатке.
        funded = (
            CreditEntry.objects.annotate(net=models.F("payment_tiyin") * 10000)
            .filter(
                organization_id=run.organization_id,
                kind=Kind.FUND,
                net__gte=models.functions.Cast("amount", models.BigIntegerField())
                * run.pricing["net_credit"],
            )
            .aggregate(total=Sum("amount", default=0))["total"]
        )
        paid_movements = CreditEntry.objects.filter(
            organization_id=run.organization_id,
            kind__in=[Kind.HOLD, Kind.RETURN],
            run__pricing__trial=False,
        ).aggregate(net=Sum("amount", default=0))["net"]
        trial = funded + paid_movements < tariff.cost
        if trial and (
            run.kind in ("call", "background") or not run.pricing["trial_cap"]
        ):
            raise ApiError("Для этой функции нужен оплаченный пакет.", 409)
        run.pricing["trial"] = trial
        run.save(update_fields=["pricing"])
    if state["balance"] < tariff.cost:
        raise ApiError("Недостаточно кредитов ИИ. Обратитесь к администратору.", 409)
    for key, label in (
        ("company", "компании"),
        (tariff.agent, "помощника"),
        ("employee", "сотрудника"),
    ):
        if state["used"][key] + tariff.cost > getattr(settings, key + "_limit"):
            raise ApiError(f"Недостаточно месячного лимита {label}.", 409)
    CreditEntry.objects.create(
        organization_id=run.organization_id,
        run=run,
        kind=Kind.HOLD,
        period=period,
        agent=tariff.agent,
        amount=-tariff.cost,
        reference=f"hold:{run.id}",
    )


def settle(run, success):
    # Вызывается только при закрытии под действующей арендой и блокировкой задания.
    if not run.credits:
        return
    from .billing import units

    hold = run.entries.filter(kind=Kind.HOLD).first()
    if (
        not hold
        or run.usage.filter(state__in=["unknown", "pending", "excess"]).exists()
    ):
        return
    spent = run.credits if success else 0
    if run.pricing.get("paid"):
        total = run.usage.aggregate(n=Sum("cost", default=0))["n"]
        spent = min(-hold.amount, units(run.pricing, total))
    if spent:
        CreditEntry.objects.get_or_create(
            organization_id=run.organization_id,
            reference=f"close:{run.id}",
            defaults=dict(
                run=run, agent=hold.agent, period=hold.period, kind=Kind.SPEND, amount=0
            ),
        )
    refund = -hold.amount - spent
    if refund:
        CreditEntry.objects.get_or_create(
            organization_id=run.organization_id,
            reference=f"return:{run.id}",
            defaults=dict(
                run=run,
                agent=hold.agent,
                period=hold.period,
                kind=Kind.RETURN,
                amount=refund,
            ),
        )


@transaction.atomic
def fund(org, amount, reference, payment_tiyin=None):
    """Оператор подтверждает пакет после оплаты. Повтор с другой суммой запрещён."""
    if amount not in PACKS or not reference.strip() or len(reference) > 100:
        raise ApiError("Проверьте размер пакета и номер платежа.")
    from .billing import control, policy, positive

    if payment_tiyin is not None:
        floor = positive(policy().get("net_credit"))
        if positive(payment_tiyin) * 10000 < amount * floor or floor > 2999666:
            raise ApiError("Сумма после комиссий ниже минимальной цены пакета.")
    lock_account(org)
    control()
    reference = reference.strip()
    if (
        CreditEntry.objects.filter(kind=Kind.FUND, reference="fund:" + reference)
        .exclude(organization_id=org)
        .exists()
    ):
        raise ApiError("Платёж уже проведён.", 409)
    entry, created = CreditEntry.objects.get_or_create(
        organization_id=org,
        reference="fund:" + reference.strip(),
        defaults=dict(
            kind=Kind.FUND, amount=amount, payment_tiyin=payment_tiyin, period=month()
        ),
    )
    if entry.amount != amount or entry.payment_tiyin != payment_tiyin:
        raise ApiError("Платёж уже проведён с другой суммой.", 409)
    return created
