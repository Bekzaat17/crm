"""Стартовый набор сценариев рехаба для новой компании."""

from crm.sales.models import PipelineStage

from .models import Scenario
from .params import DAY
from .recipes import RECIPES


def default_scenarios(organization):
    """(рецепт, параметры) стартового набора; этап отказа — из воронки компании."""
    refused = (
        PipelineStage.objects.filter(
            organization=organization,
            is_active=True,
            kind=PipelineStage.Kind.REFUSED,
        )
        .order_by("position")
        .first()
    )
    items = [
        ("new_lead_call", {}),
        ("response_sla", {}),
        ("admission_handoff", {}),
        ("forgotten_lead", {}),
    ]
    if refused:
        # После отказа часто возвращаются: напомнить связаться через месяц.
        items.append(
            (
                "stage_task",
                {
                    "stage": str(refused.pk),
                    "kind": "call",
                    "title": "Связаться повторно после отказа",
                    "delay": 30 * DAY,
                },
            )
        )
    return items


def create_default_scenarios(organization, enabled=True):
    Scenario.objects.bulk_create(
        Scenario(
            organization=organization,
            recipe=code,
            enabled=enabled,
            params=RECIPES[code].clean_params(organization.pk, params),
        )
        for code, params in default_scenarios(organization)
    )
