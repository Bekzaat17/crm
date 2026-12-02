from django.db.models import Count, Q
from django.http import JsonResponse

from crm.core.http import endpoint
from crm.core.pagination import page
from crm.organizations.context import get_membership
from crm.organizations.models import Branch, Membership
from crm.organizations.permissions import Perm, can
from crm.work.kinds import POLICIES
from crm.work.serializers import kind_data

from . import calls, pipeline, services, sources
from .models import Addiction, Readiness
from .selectors import (
    clients_for,
    digits_filter,
    find_client,
    find_lead,
    leads_for,
    search_clients,
)
from .serializers import (
    choices_data,
    client_data,
    lead_data,
    source_data,
    stage_data,
)

LEAD_RELATED = ("client", "assignee__user", "stage", "caller", "referrer")


@endpoint(["GET"], authenticated=True)
def metadata(request, organization_id):
    m = get_membership(request.user, organization_id)
    staff = Membership.objects.filter(
        organization_id=organization_id, is_active=True
    ).select_related("user")
    if not can(m, Perm.ASSIGN_LEADS):
        staff = staff.filter(pk=m.pk)
    return JsonResponse(
        {
            "stages": [stage_data(s) for s in pipeline.active_stages(organization_id)],
            "assignees": [
                dict(
                    id=str(x.id),
                    name=x.user.name,
                    branch_id=str(x.branch_id) if x.branch_id else None,
                )
                for x in staff.order_by("user__name")
            ],
            "branches": [
                dict(id=str(b.id), name=b.name)
                for b in Branch.objects.filter(
                    organization_id=organization_id, is_active=True
                ).order_by("name")
            ],
            "sources": [s.name for s in sources.active_sources(organization_id)],
            "addictions": choices_data(Addiction.choices),
            "readiness": choices_data(Readiness.choices),
            "task_kinds": [kind_data(p) for p in POLICIES.values()],
            "can_assign": can(m, Perm.ASSIGN_LEADS),
            "can_send": can(m, Perm.SEND_ADMISSIONS),
            "can_manage_pipeline": can(m, Perm.MANAGE_PIPELINE),
        }
    )


@endpoint(["GET", "POST"], authenticated=True)
def clients(request, organization_id):
    m = get_membership(request.user, organization_id)
    if request.method == "POST":
        return JsonResponse(
            client_data(
                services.create_client(request.user, organization_id, request.payload),
                True,
            ),
            status=201,
        )
    q = request.GET.get("q", "")
    qs = search_clients(m, q) if q.strip() else clients_for(m)
    rows, total, more = page(
        qs.order_by("-created_at", "id"), request.GET.get("page", "1")
    )
    return JsonResponse(
        {"items": [client_data(c) for c in rows], "total": total, "has_more": more}
    )


@endpoint(["GET", "POST"], authenticated=True)
def client_detail(request, organization_id, client_id):
    m = get_membership(request.user, organization_id)
    client = (
        services.update_client(
            request.user, organization_id, client_id, request.payload
        )
        if request.method == "POST"
        else find_client(m, client_id)
    )
    result = client_data(client, True)
    result["leads"] = [
        lead_data(x)
        for x in leads_for(m)
        .filter(client=client)
        .select_related(*LEAD_RELATED)
        .order_by("-created_at")
    ]
    return JsonResponse(result)


@endpoint(["POST"], authenticated=True)
def add_contact(request, organization_id, client_id):
    obj = services.create_contact(
        request.user, organization_id, client_id, request.payload
    )
    return JsonResponse({"id": str(obj.id)}, status=201)


@endpoint(["GET", "POST"], authenticated=True)
def leads(request, organization_id):
    m = get_membership(request.user, organization_id)
    if request.method == "POST":
        return JsonResponse(
            lead_data(
                services.create_lead(request.user, organization_id, request.payload)
            ),
            status=201,
        )
    qs = leads_for(m)
    q = request.GET.get("q", "").strip()[:160]
    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(client__name__icontains=q)
            | Q(client__phone__icontains=q)
            | digits_filter("client__phone_digits", q)
        )
    stage = request.GET.get("stage", "")
    if stage:
        qs = qs.filter(stage=pipeline.find_stage(organization_id, stage, active=False))
    counts = {
        str(x["stage"]): x["n"] for x in qs.values("stage").annotate(n=Count("id"))
    }
    rows, total, more = page(
        qs.select_related(*LEAD_RELATED).order_by("-updated_at", "id"),
        request.GET.get("page", "1"),
    )
    return JsonResponse(
        {
            "items": [lead_data(x) for x in rows],
            "total": total,
            "has_more": more,
            "counts": counts,
        }
    )


@endpoint(["GET", "POST"], authenticated=True)
def lead_detail(request, organization_id, lead_id):
    m = get_membership(request.user, organization_id)
    lead = (
        services.update_lead(request.user, organization_id, lead_id, request.payload)
        if request.method == "POST"
        else find_lead(m, lead_id)
    )
    result = lead_data(lead)
    # Варианты «Кто обращается»: контактные лица карточки этого клиента.
    result["client_contacts"] = [
        dict(id=str(c.id), name=c.name, relationship=c.relationship)
        for c in lead.client.contacts.order_by("name")
    ]
    result["activities"] = [
        dict(
            id=str(a.id),
            text=a.text,
            kind=a.kind,
            actor=a.actor.name if a.actor_id else "Сценарий",
            created_at=a.created_at.isoformat(),
        )
        for a in lead.activities.select_related("actor").order_by("-created_at", "id")[
            :100
        ]
    ]
    return JsonResponse(result)


@endpoint(["POST"], authenticated=True)
def comment(request, organization_id, lead_id):
    services.add_comment(request.user, organization_id, lead_id, request.payload)
    return JsonResponse({"message": "Комментарий добавлен."}, status=201)


@endpoint(["GET", "POST"], authenticated=True)
def stages(request, organization_id):
    get_membership(request.user, organization_id, Perm.MANAGE_PIPELINE)
    if request.method == "POST":
        stage = pipeline.create_stage(request.user, organization_id, request.payload)
        return JsonResponse(stage_data(stage), status=201)
    return JsonResponse(
        {"items": [stage_data(s) for s in pipeline.all_stages(organization_id)]}
    )


@endpoint(["POST"], authenticated=True)
def edit_stage(request, organization_id, stage_id):
    stage = pipeline.update_stage(
        request.user, organization_id, stage_id, request.payload
    )
    return JsonResponse(stage_data(stage))


@endpoint(["POST"], authenticated=True)
def reorder_stages(request, organization_id):
    items = pipeline.reorder_stages(request.user, organization_id, request.payload)
    return JsonResponse({"items": [stage_data(s) for s in items]})


@endpoint(["POST"], authenticated=True)
def archive_stage(request, organization_id, stage_id):
    stage, moved = pipeline.archive_stage(
        request.user, organization_id, stage_id, request.payload
    )
    return JsonResponse({**stage_data(stage), "moved_leads": moved})


@endpoint(["POST"], authenticated=True)
def restore_stage(request, organization_id, stage_id):
    return JsonResponse(
        stage_data(pipeline.restore_stage(request.user, organization_id, stage_id))
    )


@endpoint(["POST"], authenticated=True)
def edit_contact(request, organization_id, client_id, contact_id):
    contact = services.update_contact(
        request.user, organization_id, client_id, contact_id, request.payload
    )
    return JsonResponse({"id": str(contact.id), "version": contact.version})


@endpoint(["POST"], authenticated=True)
def delete_contact(request, organization_id, client_id, contact_id):
    services.delete_contact(request.user, organization_id, client_id, contact_id)
    return JsonResponse({"message": "Контактное лицо удалено."})


@endpoint(["GET", "POST"], authenticated=True)
def lead_sources(request, organization_id):
    if request.method == "POST":
        source = sources.create_source(request.user, organization_id, request.payload)
        return JsonResponse(source_data(source), status=201)
    get_membership(request.user, organization_id, Perm.MANAGE_PIPELINE)
    return JsonResponse(
        {"items": [source_data(s) for s in sources.all_sources(organization_id)]}
    )


@endpoint(["POST"], authenticated=True)
def edit_lead_source(request, organization_id, source_id):
    source = sources.rename_source(
        request.user, organization_id, source_id, request.payload
    )
    return JsonResponse(source_data(source))


@endpoint(["POST"], authenticated=True)
def archive_lead_source(request, organization_id, source_id):
    source = sources.set_source_active(request.user, organization_id, source_id, False)
    return JsonResponse(source_data(source))


@endpoint(["POST"], authenticated=True)
def restore_lead_source(request, organization_id, source_id):
    source = sources.set_source_active(request.user, organization_id, source_id, True)
    return JsonResponse(source_data(source))


@endpoint(["POST"], authenticated=True)
def log_call(request, organization_id, lead_id):
    lead = calls.log_call(request.user, organization_id, lead_id, request.payload)
    return JsonResponse(lead_data(lead), status=201)


SEARCH_CLIENTS = 8
SEARCH_LEADS_PER_CLIENT = 3


@endpoint(["GET"], authenticated=True)
def search(request, organization_id):
    """Глобальный поиск: карточки по ФИО и телефону с их обращениями."""
    member = get_membership(request.user, organization_id)
    query = request.GET.get("q", "").strip()
    if len(query) < 2:
        return JsonResponse({"items": []})
    clients = list(search_clients(member, query).order_by("name")[:SEARCH_CLIENTS])
    leads = (
        leads_for(member)
        .filter(client__in=clients)
        .select_related("stage")
        .order_by("-updated_at")
    )
    by_client = {client.pk: [] for client in clients}
    for lead in leads:
        if len(by_client[lead.client_id]) < SEARCH_LEADS_PER_CLIENT:
            by_client[lead.client_id].append(
                {
                    "id": str(lead.id),
                    "title": lead.title,
                    "stage": lead.stage.name,
                    "stage_kind": lead.stage.kind,
                }
            )
    return JsonResponse(
        {
            "items": [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "phone": c.phone,
                    "leads": by_client[c.pk],
                }
                for c in clients
            ]
        }
    )
