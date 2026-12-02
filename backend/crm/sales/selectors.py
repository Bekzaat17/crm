"""Правила видимости обращений и карточек. Область задаёт политика роли."""

from django.db.models import Q

from crm.core.errors import ApiError
from crm.core.phones import phone_digits
from crm.organizations.permissions import policy_for

from .models import Client, Lead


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


def search_clients(member, query):
    """Доступные карточки по ФИО или телефону клиента и его родственников."""
    query = query.strip()[:160]
    return (
        clients_for(member)
        .filter(
            Q(name__icontains=query)
            | Q(phone__icontains=query)
            | Q(contacts__phone__icontains=query)
            | digits_filter("phone_digits", query)
            | digits_filter("contacts__phone_digits", query)
            | Q(contacts__name__icontains=query)
        )
        .distinct()
    )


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
