from django.http import JsonResponse

from crm.core.http import endpoint
from crm.core.pagination import page
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.selectors import leads_for
from crm.sales.serializers import lead_data

from . import distribution, forms, selectors, services
from .http import public_form_endpoint
from .serializers import form_data, match_data, rule_data

THANKS = "Спасибо! Мы свяжемся с вами в ближайшее время."

# --- Кабинет CRM (сессия и CSRF) ---


@endpoint(["GET"], authenticated=True)
def inbox(request, organization_id):
    member = get_membership(request.user, organization_id)
    rows, total, more = page(selectors.inbox(member), request.GET.get("page", "1"))
    return JsonResponse(
        {"items": [lead_data(x) for x in rows], "total": total, "has_more": more}
    )


@endpoint(["POST"], authenticated=True)
def take_inquiry(request, organization_id):
    lead = services.take_inquiry(request.user, organization_id, request.payload)
    member = get_membership(request.user, organization_id)
    # Менеджер не видит заявку, отданную другому по очереди: интерфейс
    # покажет, кому она ушла, вместо перехода в недоступную карточку.
    visible = leads_for(member).filter(pk=lead.pk).exists()
    return JsonResponse({**lead_data(lead), "visible": visible}, status=201)


@endpoint(["GET"], authenticated=True)
def lookup(request, organization_id):
    member = get_membership(request.user, organization_id)
    phone = request.GET.get("phone", "")[:40]
    clients, hidden = selectors.phone_matches(member, phone)
    member_leads = list(
        leads_for(member)
        .filter(client__in=clients)
        .select_related("stage")
        .order_by("-created_at")
    )
    return JsonResponse(
        {
            "matches": [match_data(c, member_leads, phone) for c in clients],
            "hidden": hidden,
        }
    )


@endpoint(["GET", "POST"], authenticated=True)
def distribution_rule(request, organization_id):
    if request.method == "POST":
        rule = distribution.update_rule(request.user, organization_id, request.payload)
    else:
        get_membership(request.user, organization_id, Perm.MANAGE_INTAKE)
        rule = distribution.rule_for(organization_id)
    return JsonResponse(rule_data(rule, distribution.candidates(rule)))


@endpoint(["GET", "POST"], authenticated=True)
def web_forms(request, organization_id):
    if request.method == "POST":
        form = forms.create_form(request.user, organization_id, request.payload)
        return JsonResponse(form_data(form), status=201)
    get_membership(request.user, organization_id, Perm.MANAGE_INTAKE)
    return JsonResponse(
        {"items": [form_data(f) for f in forms.company_forms(organization_id)]}
    )


@endpoint(["POST"], authenticated=True)
def edit_web_form(request, organization_id, form_id):
    form = forms.update_form(request.user, organization_id, form_id, request.payload)
    return JsonResponse(form_data(form))


@endpoint(["POST"], authenticated=True)
def rotate_web_form_key(request, organization_id, form_id):
    return JsonResponse(
        form_data(forms.rotate_key(request.user, organization_id, form_id))
    )


# --- Публичная форма сайта (без cookie, только ключ формы) ---


@public_form_endpoint
def submit_web_form(request, public_key):
    # Ловушка для ботов: скрытое поле заполняют только программы. Ответ тот
    # же, что и при успехе, чтобы бот не подбирал обход.
    if request.payload.get("website"):
        return JsonResponse({"message": THANKS}, status=201)
    _, created = forms.submit(public_key, request.payload)
    return JsonResponse({"message": THANKS}, status=201 if created else 200)
