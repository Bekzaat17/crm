"""Справочник источников обращений компании.

Источник с обращениями не удаляется, а архивируется: обращения сохраняют
название, по которому их считает аналитика.
"""

from django.db import transaction

from crm.core.errors import ApiError
from crm.core.validation import clean_text, identifier, require_version, unique_name
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm

from .models import LeadSource

MAX_SOURCES = 50
DEFAULT_SOURCES = (
    "Звонок",
    "WhatsApp",
    "Instagram",
    "Сайт",
    "2ГИС",
    "Telegram",
    "Рекомендация выпускника",
    "Повторное обращение",
)


def create_default_sources(organization):
    LeadSource.objects.bulk_create(
        LeadSource(organization=organization, name=name, position=position)
        for position, name in enumerate(DEFAULT_SOURCES)
    )


def active_sources(company_id):
    return LeadSource.objects.filter(
        organization_id=company_id, is_active=True
    ).order_by("position", "name")


def all_sources(company_id):
    return LeadSource.objects.filter(organization_id=company_id).order_by(
        "-is_active", "position", "name"
    )


def clean_source(company_id, value):
    """Название действующего источника компании; пустое значение допустимо."""
    if value is None:
        return ""
    if not isinstance(value, str) or len(value.strip()) > 120:
        raise ApiError("Выберите источник из списка.")
    name = value.strip()
    if not name:
        return ""
    for source in active_sources(company_id).values_list("name", flat=True):
        if source.casefold() == name.casefold():
            return source
    raise ApiError("Выберите источник из списка компании.")


def _find(company_id, source_id):
    source = (
        LeadSource.objects.select_for_update()
        .filter(organization_id=company_id, pk=identifier(source_id))
        .first()
    )
    if not source:
        raise ApiError("Источник не найден.", 404)
    return source


def _unique(company_id, name, excluding=None):
    others = active_sources(company_id).exclude(pk=excluding)
    return unique_name(
        name, others.values_list("name", flat=True), "Такой источник уже есть."
    )


def _name(data):
    return clean_text(data.get("name"), "Название источника", 120)


@transaction.atomic
def create_source(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_PIPELINE, lock=True)
    if active_sources(company_id).count() >= MAX_SOURCES:
        raise ApiError(f"Не более {MAX_SOURCES} источников.")
    last = active_sources(company_id).order_by("-position").first()
    source = LeadSource.objects.create(
        organization_id=company_id,
        name=_unique(company_id, _name(data)),
        position=(last.position + 1) if last else 0,
    )
    audit.record(company_id, actor, "source.created", source.id)
    return source


@transaction.atomic
def rename_source(actor, company_id, source_id, data):
    get_membership(actor, company_id, Perm.MANAGE_PIPELINE, lock=True)
    source = _find(company_id, source_id)
    require_version(source, data, "Источник изменился. Обновите список.")
    source.name = _unique(company_id, _name(data), source.pk)
    source.version += 1
    source.save(update_fields=["name", "version"])
    audit.record(company_id, actor, "source.updated", source.id)
    return source


@transaction.atomic
def set_source_active(actor, company_id, source_id, active):
    get_membership(actor, company_id, Perm.MANAGE_PIPELINE, lock=True)
    source = _find(company_id, source_id)
    if source.is_active == active:
        return source
    if active:
        _unique(company_id, source.name)
    source.is_active = active
    source.version += 1
    source.save(update_fields=["is_active", "version"])
    audit.record(
        company_id, actor, "source.restored" if active else "source.archived", source.id
    )
    return source
