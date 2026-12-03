"""Правила видимости обращений и карточек. Область задаёт политика роли."""

from django.db.models import Exists, OuterRef, Q

from crm.core.errors import ApiError
from crm.core.phones import phone_digits
from crm.organizations.permissions import policy_for

from .models import Client, Lead, RelatedContact

SEARCH_CLIENTS = 8
SEARCH_LEADS_PER_CLIENT = 3


def leads_for(member):
    queryset = Lead.objects.filter(organization_id=member.organization_id)
    return policy_for(member).scope.leads(member, queryset)


def clients_for(member):
    queryset = Client.objects.filter(organization_id=member.organization_id)
    return policy_for(member).scope.clients(member, queryset)


def digits_filter(field, query):
    """Поиск по номеру в любом формате: «8 701…» найдёт «+7 701…»."""
    digits = phone_digits(query)
    return Q(**{f"{field}__contains": digits}) if len(digits) >= 4 else Q(pk=None)


def _person_matches(query):
    """ФИО или телефон в любом формате — у клиента и у родственника."""
    return (
        Q(name__icontains=query)
        | Q(phone__icontains=query)
        | digits_filter("phone_digits", query)
    )


def search_clients(member, query):
    """Доступные карточки по ФИО или телефону клиента и его родственников."""
    query = query.strip()[:160]
    # EXISTS вместо JOIN: карточка не дублируется по числу родственников.
    relative = RelatedContact.objects.filter(client=OuterRef("pk")).filter(
        _person_matches(query)
    )
    return clients_for(member).filter(_person_matches(query) | Exists(relative))


def global_search(member, query):
    """Карточки по ФИО и телефону и их последние обращения: [(клиент, [...])]."""
    clients = list(search_clients(member, query).order_by("name")[:SEARCH_CLIENTS])
    leads = (
        leads_for(member)
        .filter(client__in=clients)
        .order_by("-updated_at")
        .values("id", "client_id", "title", "stage__name")
    )
    by_client = {client.pk: [] for client in clients}
    for lead in leads:
        found = by_client[lead["client_id"]]
        if len(found) < SEARCH_LEADS_PER_CLIENT:
            found.append(lead)
    return [(client, by_client[client.pk]) for client in clients]


def find_client(member, pk, lock=False):
    # distinct + FOR UPDATE не поддерживается PostgreSQL: сначала проверяем область доступа.
    if not clients_for(member).filter(pk=pk).exists():
        raise ApiError("Клиент не найден.", 404)
    queryset = Client.objects.filter(pk=pk, organization_id=member.organization_id)
    if not lock:
        return queryset.get()
    client = queryset.select_for_update().get()
    # Пока ждали блокировку, доступ могли отозвать (переназначение обращения).
    if not clients_for(member).filter(pk=pk).exists():
        raise ApiError("Клиент не найден.", 404)
    return client


def find_lead(member, pk, lock=False):
    queryset = leads_for(member)
    if lock:
        queryset = queryset.select_for_update()
    lead = queryset.filter(pk=pk).first()
    if not lead:
        raise ApiError("Обращение не найдено.", 404)
    return lead
