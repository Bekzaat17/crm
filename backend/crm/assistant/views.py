from django.http import JsonResponse

from crm.core.http import endpoint
from crm.organizations.context import get_membership

from . import services
from .serializers import availability_data, run_data


@endpoint(["GET", "POST"], authenticated=True)
def assistant_settings(request, organization_id):
    if request.method == "POST":
        services.update_settings(request.user, organization_id, request.payload)
    else:
        get_membership(request.user, organization_id)
    return JsonResponse(availability_data(services.availability(organization_id)))


@endpoint(["GET"], authenticated=True)
def lead_runs(request, organization_id, lead_id):
    runs = services.lead_runs(request.user, organization_id, lead_id)
    return JsonResponse({"items": [run_data(r) for r in runs]})


@endpoint(["POST"], authenticated=True)
def analyze_lead(request, organization_id, lead_id):
    run = services.request_analysis(request.user, organization_id, lead_id)
    return JsonResponse(run_data(run), status=201)


@endpoint(["POST"], authenticated=True, multipart=True)
def analyze_call(request, organization_id, lead_id):
    run = services.request_call_analysis(
        request.user, organization_id, lead_id, request.FILES.get("audio")
    )
    return JsonResponse(run_data(run), status=201)
