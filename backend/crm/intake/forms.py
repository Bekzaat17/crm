"""Формы заявок для сайта центра.

Отправка формы создаёт обращение через фасад приёма. Повторная отправка того
же номера в ту же форму в течение DUPLICATE_WINDOW возвращает прежнюю заявку:
отправки одной формы сериализуются блокировкой её записи.
"""

import secrets
from dataclasses import replace
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.validation import clean_text, optional, require_version
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.services import company_branch
from crm.sales.sources import active_sources, clean_source

from .models import LeadAttribution, WebForm
from .services import (
    Inquiry,
    clean_phone,
    default_branch,
    fallback_assignee,
    register,
)

DUPLICATE_WINDOW = timedelta(minutes=30)
MAX_FORMS = 20
UTM_FIELDS = (
    ("utm_source", 120),
    ("utm_medium", 120),
    ("utm_campaign", 200),
    ("utm_content", 200),
    ("utm_term", 200),
)


def _new_key():
    return f"wf_{secrets.token_urlsafe(18)}"


def company_forms(company_id):
    return WebForm.objects.filter(organization_id=company_id).order_by(
        "-is_active", "name"
    )


def _find(company_id, form_id):
    form = (
        WebForm.objects.select_for_update()
        .filter(organization_id=company_id, pk=form_id)
        .first()
    )
    if form is None:
        raise ApiError("Форма не найдена.", 404)
    return form


def _apply_settings(form, company_id, data):
    if "name" in data:
        form.name = clean_text(data["name"], "Название формы", 120)
    if "source" in data:
        form.source = clean_source(company_id, data["source"])
    if "branch_id" in data:
        form.branch = company_branch(company_id, data["branch_id"])
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise ApiError("Состояние формы должно быть логическим значением.")
        form.is_active = data["is_active"]


@transaction.atomic
def create_form(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_INTAKE, lock=True)
    if company_forms(company_id).count() >= MAX_FORMS:
        raise ApiError(f"Не более {MAX_FORMS} форм.")
    form = WebForm(
        organization_id=company_id,
        public_key=_new_key(),
        created_by=actor,
        branch=default_branch(company_id),
        source="Сайт" if "Сайт" in _source_names(company_id) else "",
    )
    _apply_settings(form, company_id, {"name": "Форма на сайте", **data})
    form.save()
    audit.record(company_id, actor, "web_form.created", form.id)
    return form


@transaction.atomic
def update_form(actor, company_id, form_id, data):
    get_membership(actor, company_id, Perm.MANAGE_INTAKE, lock=True)
    form = _find(company_id, form_id)
    require_version(form, data, "Форма изменилась. Обновите страницу.")
    _apply_settings(form, company_id, data)
    form.version += 1
    form.save()
    audit.record(company_id, actor, "web_form.updated", form.id)
    return form


@transaction.atomic
def rotate_key(actor, company_id, form_id):
    """Новый ключ: старый код на сайте перестаёт принимать заявки."""
    get_membership(actor, company_id, Perm.MANAGE_INTAKE, lock=True)
    form = _find(company_id, form_id)
    form.public_key = _new_key()
    form.version += 1
    form.save(update_fields=["public_key", "version"])
    audit.record(company_id, actor, "web_form.key_rotated", form.id)
    return form


def _source_names(company_id):
    return set(active_sources(company_id).values_list("name", flat=True))


def _attribution(data):
    values = {name: optional(data, name, size, name) for name, size in UTM_FIELDS}
    values["page"] = optional(data, "page", 500, "Страница")
    return values


@transaction.atomic
def submit(public_key, data):
    """Заявка с сайта → (обращение, создано ли новое)."""
    form = (
        WebForm.objects.select_for_update()
        .filter(public_key=public_key, is_active=True)
        .first()
    )
    if form is None:
        raise ApiError("Форма не найдена или отключена.", 404)
    inquiry = Inquiry(
        phone=clean_phone(data.get("phone")),
        caller_name=clean_text(data.get("name"), "Имя", 240),
        comment=optional(data, "comment", 2000, "Сообщение"),
        title="Заявка с сайта",
    )
    attribution = _attribution(data)
    previous = (
        LeadAttribution.objects.filter(
            form=form,
            phone_digits=inquiry.digits,
            created_at__gte=timezone.now() - DUPLICATE_WINDOW,
        )
        .select_related("lead")
        .first()
    )
    if previous:
        return previous.lead, False
    # Источник формы могли отправить в архив: заявку всё равно принимаем.
    source = form.source if form.source in _source_names(form.organization_id) else ""
    branch = (
        form.branch if form.branch.is_active else default_branch(form.organization_id)
    )
    lead = register(
        form.created_by,
        form.organization_id,
        replace(inquiry, profile={"source": source}),
        branch=branch,
        fallback=fallback_assignee(form.organization_id, form.created_by_id),
        note=f"Заявка с сайта: форма «{form.name}»",
        by_staff=False,
    )
    LeadAttribution.objects.create(
        lead=lead, form=form, phone_digits=inquiry.digits, **attribution
    )
    return lead, True
