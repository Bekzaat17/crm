"""Операции платформы: только суперпользователь создаёт компании.

Глобальная роль не даёт доступа к данным компаний: суперпользователь видит
сведения о компании только как её участник."""

import logging

from django.db import transaction
from django.db.models.deletion import ProtectedError

from crm.assistant.models import CreditEntry
from crm.automation.defaults import create_default_scenarios
from crm.core.errors import ApiError
from crm.core.validation import clean_email, clean_text
from crm.notifications.models import OutboundMessage
from crm.organizations import audit
from crm.organizations.models import Membership, Organization
from crm.organizations.services import (
    close_owner_invitations,
    create_organization,
    invite_owner,
)
from crm.sales.models import Client
from crm.sales.setup import prepare_company

from .selectors import owner_status


def require_platform_admin(user):
    if not (user.is_authenticated and user.is_active and user.is_superuser):
        raise ApiError(
            "Управлять компаниями может только администратор платформы.", 403
        )


@transaction.atomic
def create_company(actor, data):
    """Без почты владельца владельцем становится сам администратор платформы."""
    require_platform_admin(actor)
    name = clean_text(data.get("name"), "Название компании", 160)
    raw_email = data.get("owner_email") or ""
    if not isinstance(raw_email, str):
        raise ApiError("Укажите корректный адрес электронной почты.")
    owner_email = clean_email(raw_email) if raw_email.strip() else actor.email
    self_owned = owner_email.lower() == actor.email.lower()
    organization = create_organization(actor, name, actor if self_owned else None)
    prepare_company(organization)
    create_default_scenarios(organization)
    if not self_owned:
        invite_owner(actor, organization, owner_email)
    return organization


def _locked_company(actor, organization_id):
    require_platform_admin(actor)
    organization = (
        Organization.objects.select_for_update().filter(pk=organization_id).first()
    )
    if not organization:
        raise ApiError("Компания не найдена.", 404)
    return organization


@transaction.atomic
def reinvite_owner(actor, organization_id, data):
    organization = _locked_company(actor, organization_id)
    return invite_owner(actor, organization, clean_email(data.get("owner_email")))


@transaction.atomic
def update_company(actor, organization_id, data):
    org = _locked_company(actor, organization_id)
    if org.name != data.get("previous_name"):
        raise ApiError("Название изменилось. Обновите список компаний.", 409)
    name = clean_text(data.get("name"), "Название компании", 160)
    if org.name != name:
        org.name = name
        org.save(update_fields=["name"])
        audit.record(org.pk, actor, "organization.renamed", org.pk)
    if "owner_email" not in data:
        return "Название компании изменено."
    status = owner_status(org)
    if data.get("previous_owner") != status:
        raise ApiError("Владелец или приглашение изменились. Обновите список.", 409)
    email = clean_email(data["owner_email"])
    owner = (
        org.memberships.select_for_update()
        .filter(is_active=True, role=Membership.Role.OWNER)
        .first()
    )
    if owner and email == status["email"].lower():
        close_owner_invitations(actor, org.pk)
        return "Передача владения отменена."
    invite_owner(actor, org, email, replaces=owner)
    return "Настройки сохранены. Приглашение отправлено на " + email + "."


@transaction.atomic
def delete_company(actor, organization_id, data):
    org = _locked_company(actor, organization_id)
    if data.get("confirmation") != org.name:
        raise ApiError("Для удаления введите текущее название компании.")
    if (
        Client.objects.filter(organization=org).exists()
        or CreditEntry.objects.filter(
            organization=org, kind=CreditEntry.Kind.FUND
        ).exists()
    ):
        raise ApiError(
            "Нельзя удалить компанию с клиентами или пополнениями баланса.", 409
        )
    keys = [f"invitation:{pk}" for pk in org.invitations.values_list("pk", flat=True)]
    OutboundMessage.objects.filter(
        dedup_key__in=keys, status__in=["pending", "retry"]
    ).update(status="cancelled", subject="", body="", url="")
    try:
        org.delete()
    except ProtectedError:
        raise ApiError("Удаление невозможно. У компании есть защищённые записи.", 409)
    # Журнал самой компании удаляется вместе с ней.
    transaction.on_commit(
        lambda: logging.getLogger(__name__).warning(
            "organization.deleted organization=%s actor=%s", organization_id, actor.pk
        )
    )
