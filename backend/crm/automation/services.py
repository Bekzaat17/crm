"""Настройка сценариев компании: включение, параметры, добавление и удаление."""

from django.db import transaction

from crm.core.errors import ApiError
from crm.core.validation import require_version
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm

from .models import Scenario
from .recipes import recipe_for

MAX_SCENARIOS = 30


def company_scenarios(company_id):
    return Scenario.objects.filter(organization_id=company_id).order_by(
        "created_at", "pk"
    )


def _find(company_id, scenario_id):
    scenario = (
        Scenario.objects.select_for_update()
        .filter(organization_id=company_id, pk=scenario_id)
        .first()
    )
    if scenario is None:
        raise ApiError("Сценарий не найден.", 404)
    return scenario


@transaction.atomic
def add_scenario(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_AUTOMATION, lock=True)
    recipe = recipe_for(data.get("recipe"))
    existing = company_scenarios(company_id)
    if existing.count() >= MAX_SCENARIOS:
        raise ApiError(f"Не более {MAX_SCENARIOS} сценариев.")
    if not recipe.repeatable and existing.filter(recipe=recipe.code).exists():
        raise ApiError("Такой сценарий уже есть — измените его настройки.", 409)
    scenario = Scenario.objects.create(
        organization_id=company_id,
        recipe=recipe.code,
        params=recipe.clean_params(company_id, data.get("params")),
    )
    audit.record(company_id, actor, "scenario.created", scenario.id)
    return scenario


@transaction.atomic
def update_scenario(actor, company_id, scenario_id, data):
    get_membership(actor, company_id, Perm.MANAGE_AUTOMATION, lock=True)
    scenario = _find(company_id, scenario_id)
    require_version(scenario, data, "Сценарий изменился. Обновите страницу.")
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise ApiError("Некорректное значение переключателя.")
        scenario.enabled = data["enabled"]
    if "params" in data:
        recipe = recipe_for(scenario.recipe)
        scenario.params = recipe.clean_params(
            company_id, {**scenario.params, **(data["params"] or {})}
        )
    scenario.version += 1
    scenario.save()
    audit.record(company_id, actor, "scenario.updated", scenario.id)
    return scenario


@transaction.atomic
def delete_scenario(actor, company_id, scenario_id):
    get_membership(actor, company_id, Perm.MANAGE_AUTOMATION, lock=True)
    scenario = _find(company_id, scenario_id)
    audit.record(company_id, actor, "scenario.deleted", scenario.id)
    scenario.delete()
