"""Выполнение сценариев.

Событийные рецепты запускает подписчик доменных событий (Observer) внутри
транзакции доставки события; периодические — `scan_scenarios` из
`run_worker`. План выполняется один раз: ключ запуска уникален для
сценария и обращения.
"""

import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from crm.events.registry import subscriber
from crm.sales.models import Lead

from .models import Scenario, ScenarioRun
from .recipes import RECIPES, Plan

logger = logging.getLogger(__name__)

EVENT_TYPES = frozenset().union(*(r.events for r in RECIPES.values()))
PERIODIC = [code for code, recipe in RECIPES.items() if recipe.periodic]


@transaction.atomic
def execute(scenario: Scenario, plan: Plan) -> ScenarioRun | None:
    """Выполнить план; None — по этому ключу сценарий уже срабатывал."""
    title = RECIPES[scenario.recipe].title
    try:
        with transaction.atomic():
            run = ScenarioRun.objects.create(
                scenario=scenario, lead=plan.lead, key=plan.key[:120], title=title
            )
    except IntegrityError:
        return None
    note = f"Сценарий «{title}»"
    run.summary = "; ".join(
        action.apply(plan.lead, note, run.pk) for action in plan.actions
    )[:500]
    run.save(update_fields=["summary"])
    return run


def _enabled(organization_id, codes):
    return Scenario.objects.filter(
        organization_id=organization_id, enabled=True, recipe__in=codes
    )


@subscriber("automation.scenarios", *EVENT_TYPES)
@transaction.atomic
def on_event(event):
    codes = [code for code, r in RECIPES.items() if event.type in r.events]
    scenarios = list(_enabled(event.organization_id, codes))
    if not scenarios:
        return
    lead = (
        Lead.objects.select_for_update(of=("self",))
        .filter(pk=event.subject_id, organization_id=event.organization_id)
        .select_related("assignee__user", "stage")
        .first()
    )
    if lead is None:
        return
    for scenario in scenarios:
        plan = RECIPES[scenario.recipe].on_event(scenario, event, lead)
        if plan is not None:
            execute(scenario, plan)


def scan_scenarios(now=None) -> int:
    """Периодические сценарии всех компаний; возвращает число запусков.

    Сбой одного сценария не останавливает остальные: его план откатывается
    целиком и будет выполнен при следующей проверке.
    """
    now = now or timezone.now()
    runs = 0
    for scenario in Scenario.objects.filter(enabled=True, recipe__in=PERIODIC):
        try:
            for plan in RECIPES[scenario.recipe].scan(scenario, now):
                runs += execute(scenario, plan) is not None
        except Exception as exc:  # noqa: BLE001 — в журнал только тип ошибки
            logger.warning(
                "Сценарий %s не выполнен: %s", scenario.pk, type(exc).__name__
            )
    return runs
