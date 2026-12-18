from django.http import JsonResponse
from django.utils import timezone

from crm.core.http import endpoint
from crm.core.pagination import page
from crm.organizations.context import get_membership
from crm.sales.selectors import leads_for
from crm.sales.serializers import LEAD_RELATED, lead_data

from . import shifts
from .calendar import week
from .my_day import my_day
from .selectors import contacts_due as due_contacts
from .selectors import end_of_today, filtered_tasks
from .serializers import TASK_RELATED, task_data
from .services import create_task, update_task


@endpoint(["GET"], authenticated=True)
def tasks(request, organization_id):
    member = get_membership(request.user, organization_id)
    queryset = filtered_tasks(
        member, request.GET.get("status", "open"), request.GET.get("kind", "")
    ).select_related(*TASK_RELATED)
    if request.GET.get("mine") == "1":
        queryset = queryset.filter(lead__assignee=member)
    rows, total, more = page(queryset, request.GET.get("page", "1"))
    return JsonResponse(
        {"items": [task_data(task) for task in rows], "total": total, "has_more": more}
    )


@endpoint(["POST"], authenticated=True)
def add_task(request, organization_id, lead_id):
    task = create_task(request.user, organization_id, lead_id, request.payload)
    return JsonResponse(task_data(task), status=201)


@endpoint(["POST"], authenticated=True)
def edit_task(request, organization_id, task_id):
    task = update_task(request.user, organization_id, task_id, request.payload)
    return JsonResponse(task_data(task))


@endpoint(["GET"], authenticated=True)
def contacts_due(request, organization_id):
    member = get_membership(request.user, organization_id)
    leads = leads_for(member)
    if request.GET.get("mine") == "1":
        leads = leads.filter(assignee=member)
    until = end_of_today() if request.GET.get("today") == "1" else timezone.now()
    queryset = due_contacts(leads, until).select_related(*LEAD_RELATED)
    rows, total, more = page(queryset, request.GET.get("page", "1"))
    return JsonResponse(
        {"items": [lead_data(lead) for lead in rows], "total": total, "has_more": more}
    )


@endpoint(["GET"], authenticated=True)
def calendar(request, organization_id):
    member = get_membership(request.user, organization_id)
    return JsonResponse(
        week(
            member,
            request.GET.get("start", ""),
            request.GET.get("kind", ""),
            mine=request.GET.get("mine") == "1",
        )
    )


@endpoint(["GET"], authenticated=True)
def my_day_view(request, organization_id):
    member = get_membership(request.user, organization_id)
    return JsonResponse(my_day(member))


@endpoint(["GET", "POST"], authenticated=True)
def shift_list(request, organization_id):
    if request.method == "POST":
        return JsonResponse(
            {"count": shifts.offer(request.user, organization_id, request.payload)},
            status=201,
        )
    return JsonResponse(shifts.overview(get_membership(request.user, organization_id)))


@endpoint(["POST"], authenticated=True)
def shift_action(request, organization_id, shift_id):
    return JsonResponse(
        {
            "count": shifts.resolve(
                request.user, organization_id, shift_id, request.payload.get("action")
            )
        }
    )
