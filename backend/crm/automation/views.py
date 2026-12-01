from django.http import JsonResponse

from crm.core.http import endpoint
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.pipeline import active_stages
from crm.sales.selectors import find_lead

from . import services
from .recipes import RECIPES
from .serializers import recipe_data, run_data, scenario_data


def _active_stage_ids(company_id):
    return {str(pk) for pk in active_stages(company_id).values_list("pk", flat=True)}


@endpoint(["GET", "POST"], authenticated=True)
def scenarios(request, organization_id):
    if request.method == "POST":
        scenario = services.add_scenario(request.user, organization_id, request.payload)
        return JsonResponse(
            scenario_data(scenario, _active_stage_ids(organization_id)), status=201
        )
    get_membership(request.user, organization_id, Perm.MANAGE_AUTOMATION)
    stages = _active_stage_ids(organization_id)
    return JsonResponse(
        {
            "items": [
                scenario_data(s, stages)
                for s in services.company_scenarios(organization_id)
            ],
            "catalog": [recipe_data(r) for r in RECIPES.values()],
        }
    )


@endpoint(["POST"], authenticated=True)
def edit_scenario(request, organization_id, scenario_id):
    scenario = services.update_scenario(
        request.user, organization_id, scenario_id, request.payload
    )
    return JsonResponse(scenario_data(scenario, _active_stage_ids(organization_id)))


@endpoint(["POST"], authenticated=True)
def delete_scenario(request, organization_id, scenario_id):
    services.delete_scenario(request.user, organization_id, scenario_id)
    return JsonResponse({"message": "Сценарий удалён."})


@endpoint(["GET"], authenticated=True)
def lead_runs(request, organization_id, lead_id):
    member = get_membership(request.user, organization_id)
    lead = find_lead(member, lead_id)
    runs = lead.scenario_runs.order_by("-created_at", "-id")[:20]
    return JsonResponse({"items": [run_data(r) for r in runs]})
