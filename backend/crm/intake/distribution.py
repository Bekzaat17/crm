"""Распределение новых заявок между менеджерами.

Режим хранится в `DistributionRule`; стратегию по режиму выбирает
`distributor_for` (Factory). Заявку филиала получают сотрудники этого
филиала и те, у кого филиал не указан; если таких нет — все участники,
чтобы заявка не потерялась. Очередь меняется под блокировкой правила,
поэтому две одновременные заявки не уходят одному менеджеру «по очереди».
"""

from typing import Protocol

from django.db import transaction
from django.db.models import Count

from crm.core.errors import ApiError
from crm.core.validation import identifier, require_version
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.models import Membership
from crm.organizations.permissions import Perm
from crm.sales.models import Lead, PipelineStage

from .models import DistributionRule, DistributionTurn

Mode = DistributionRule.Mode
MAX_PARTICIPANTS = 100
Turns = dict  # id сотрудника → номер его последней выдачи


class Distributor(Protocol):
    def choose(self, pool: list[Membership], turns: Turns) -> Membership: ...


class RoundRobin:
    """Тот, кто дольше всех не получал заявку; новые участники — первыми."""

    def choose(self, pool, turns):
        return min(pool, key=lambda member: turns.get(member.pk, 0))


class LeastLoaded:
    """Меньше всего открытых обращений; при равенстве — по очереди."""

    def choose(self, pool, turns):
        load = dict(
            Lead.objects.filter(assignee__in=pool, stage__kind=PipelineStage.Kind.OPEN)
            .values_list("assignee_id")
            .annotate(count=Count("id"))
        )
        return min(
            pool, key=lambda member: (load.get(member.pk, 0), turns.get(member.pk, 0))
        )


DISTRIBUTORS: dict[str, Distributor] = {
    Mode.ROUND_ROBIN: RoundRobin(),
    Mode.LEAST_LOADED: LeastLoaded(),
}


def distributor_for(mode) -> Distributor | None:
    """Стратегия режима; ручной режим распределения не выполняет."""
    return DISTRIBUTORS.get(mode)


def rule_for(company_id, lock=False):
    rule, _ = DistributionRule.objects.get_or_create(organization_id=company_id)
    if lock:
        rule = DistributionRule.objects.select_for_update().get(pk=rule.pk)
    return rule


def candidates(rule):
    return list(
        rule.participants.filter(organization_id=rule.organization_id, is_active=True)
        .select_related("user")
        .order_by("created_at", "pk")
    )


def branch_pool(participants, branch_id):
    """Сотрудники филиала и без филиала; если таких нет — все участники."""
    local = [m for m in participants if m.branch_id in (branch_id, None)]
    return local or participants


def next_assignee(company_id, branch_id) -> Membership | None:
    """Следующий ответственный по правилу компании; None — правило не задано
    или некому раздавать, тогда решает вызывающий код."""
    rule = rule_for(company_id, lock=True)
    distributor = distributor_for(rule.mode)
    pool = branch_pool(candidates(rule), branch_id) if distributor else []
    if not pool:
        return None
    turns = dict(rule.turns.filter(member__in=pool).values_list("member_id", "number"))
    chosen = distributor.choose(pool, turns)
    rule.handed_out += 1
    rule.save(update_fields=["handed_out"])
    # Один upsert вместо SELECT и UPDATE/INSERT: всё и так под блокировкой правила.
    DistributionTurn.objects.bulk_create(
        [DistributionTurn(rule=rule, member=chosen, number=rule.handed_out)],
        update_conflicts=True,
        unique_fields=["rule", "member"],
        update_fields=["number"],
    )
    return chosen


@transaction.atomic
def update_rule(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_INTAKE, lock=True)
    rule = rule_for(company_id, lock=True)
    require_version(
        rule, data, "Настройки распределения изменились. Обновите страницу."
    )
    if "mode" in data:
        if data["mode"] not in Mode.values:
            raise ApiError("Выберите способ распределения.")
        rule.mode = data["mode"]
    if "participants" in data:
        rule.participants.set(_participants(company_id, data["participants"]))
    if rule.mode != Mode.MANUAL and not candidates(rule):
        raise ApiError("Выберите сотрудников, между которыми распределять заявки.")
    rule.version += 1
    rule.save()
    audit.record(company_id, actor, "distribution.updated")
    return rule


def _participants(company_id, raw):
    if not isinstance(raw, list) or len(raw) > MAX_PARTICIPANTS:
        raise ApiError("Передайте список сотрудников.")
    ids = {identifier(value) for value in raw}
    members = list(
        Membership.objects.filter(
            pk__in=ids, organization_id=company_id, is_active=True
        )
    )
    if len(members) != len(ids):
        raise ApiError("Сотрудник недоступен в этой компании.")
    return members
