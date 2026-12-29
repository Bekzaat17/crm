from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Min, Q
from django.http import JsonResponse
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.http import endpoint
from crm.core.pagination import page
from crm.organizations.context import get_membership
from crm.sales.selectors import clients_for, find_lead, leads_for

from . import services
from .models import AftercareCase
from .serializers import case_data

Status = AftercareCase.Status
FILTERS = {"all": Q(), **{s.value: Q(status=s.value) for s in Status}}


def _require_legacy():
    if not settings.LEGACY_AFTERCARE:
        raise ApiError(
            "Раздел сопровождения закрыт. История доступна в карточке обращения.", 410
        )


def _with_details(queryset):
    return queryset.select_related(
        "lead__client", "lead__assignee__user"
    ).prefetch_related("checkins")


def _detail(case_id, status=200):
    case = _with_details(AftercareCase.objects.filter(pk=case_id)).get()
    return JsonResponse({"case": case_data(case, detail=True)}, status=status)


@endpoint(["GET"], authenticated=True)
def aftercare(request, organization_id):
    _require_legacy()
    member = get_membership(request.user, organization_id)
    status = request.GET.get("status", Status.ACTIVE)
    if status not in FILTERS:
        raise ApiError("Неизвестный фильтр.")
    cases = services.cases_for(member)
    counts = dict(cases.values_list("status").annotate(n=Count("id")))
    year_ago = timezone.now() - timedelta(days=365)
    referrals = leads_for(member).filter(
        referrer__isnull=False, created_at__gte=year_ago
    )
    # Ближайший незавершённый контакт — первым в списке.
    ordered = cases.filter(FILTERS[status]).annotate(
        next_due=Min("checkins__due_on", filter=Q(checkins__completed_at__isnull=True))
    )
    rows, total, more = page(
        _with_details(ordered).order_by("next_due", "-discharged_on", "id"),
        request.GET.get("page", "1"),
    )
    return JsonResponse(
        {
            "items": [case_data(c) for c in rows],
            "total": total,
            "has_more": more,
            # Счётчики для плиток страницы — в том же ответе, без второго запроса.
            "counts": {
                **{s.value: counts.get(s.value, 0) for s in Status},
                "referrals": referrals.count(),
            },
        }
    )


@endpoint(["GET"], authenticated=True)
def lead_aftercare(request, organization_id, lead_id):
    _require_legacy()
    member = get_membership(request.user, organization_id)
    lead = find_lead(member, lead_id)
    case = _with_details(AftercareCase.objects.filter(lead=lead)).first()
    return JsonResponse({"case": case_data(case, detail=True) if case else None})


@endpoint(["POST"], authenticated=True)
def discharge(request, organization_id, lead_id):
    _require_legacy()
    case = services.discharge(request.user, organization_id, lead_id, request.payload)
    return _detail(case.pk, status=201)


@endpoint(["POST"], authenticated=True)
def checkin(request, organization_id, checkin_id):
    _require_legacy()
    done = services.record_checkin(
        request.user, organization_id, checkin_id, request.payload
    )
    return _detail(done.case_id)


@endpoint(["POST"], authenticated=True)
def close(request, organization_id, case_id):
    _require_legacy()
    case = services.close_case(request.user, organization_id, case_id, request.payload)
    return _detail(case.pk)


@endpoint(["GET"], authenticated=True)
def graduates(request, organization_id):
    """Выпускники для поля «Рекомендовал»: доступные сотруднику карточки."""
    member = get_membership(request.user, organization_id)
    query = request.GET.get("q", "").strip()[:160]
    clients = clients_for(member).filter(
        leads__in=leads_for(member).filter(
            Q(stage__kind="admitted") | Q(aftercare__isnull=False)
        )
    )
    if query:
        clients = clients.filter(name__icontains=query)
    return JsonResponse(
        {
            "items": [
                {"id": str(c.id), "name": c.name}
                for c in clients.distinct().order_by("name")[:20]
            ]
        }
    )
