"""Приём заявки (Facade).

Одна операция скрывает от звонка и формы сайта всю подготовку обращения:
карточку пациента, звонящего родственника, распределение, обращение с
профилем, событие и комментарий. Совпадения по телефону не объединяются
автоматически: сотрудник видит подсказку и сам выбирает карточку.
"""

from dataclasses import dataclass, field

from django.db import transaction

from crm.core.errors import ApiError
from crm.core.phones import phone_digits
from crm.core.validation import clean_text, identifier, optional, require_version
from crm.organizations.context import get_membership
from crm.organizations.models import Branch, Membership
from crm.organizations.permissions import Perm, can
from crm.sales.models import Client, LeadActivity, RelatedContact
from crm.sales.selectors import find_client, find_lead, leads_for
from crm.sales.services import company_assignee, company_branch, open_lead

from .distribution import next_assignee

MIN_PHONE_DIGITS = 7
UNKNOWN_PATIENT = "Пациент (уточнить имя)"
PROFILE_FIELDS = (
    "source",
    "is_repeat",
    "relapse",
    "urgent",
    "addiction",
    "readiness",
    "language",
    "preferred_channel",
    "contact_target",
    "contact_hours",
)


def clean_phone(value):
    phone = clean_text(value, "Телефон", 40)
    if len(phone_digits(phone)) < MIN_PHONE_DIGITS:
        raise ApiError("Укажите номер телефона полностью.")
    return phone


@dataclass(frozen=True)
class Inquiry:
    """Заявка: кто звонит и о ком. relationship пуст — звонит сам пациент."""

    phone: str
    caller_name: str
    relationship: str = ""
    patient_name: str = ""
    comment: str = ""
    title: str = "Первичное обращение"
    profile: dict = field(default_factory=dict)

    @property
    def digits(self):
        return phone_digits(self.phone)

    @property
    def by_patient(self):
        return not self.relationship

    @classmethod
    def from_call(cls, data):
        return cls(
            phone=clean_phone(data.get("phone")),
            caller_name=clean_text(data.get("caller_name"), "Кто звонит", 240),
            relationship=optional(data, "relationship", 80, "Кем приходится"),
            patient_name=optional(data, "patient_name", 240, "Имя пациента"),
            comment=optional(data, "comment", 5000, "Комментарий"),
            profile={k: data[k] for k in PROFILE_FIELDS if k in data},
        )


def _patient(actor, company_id, inquiry):
    name = inquiry.patient_name or (
        inquiry.caller_name if inquiry.by_patient else UNKNOWN_PATIENT
    )
    phone = inquiry.phone if inquiry.by_patient else ""
    return Client.objects.create(
        organization_id=company_id,
        created_by=actor,
        name=name,
        phone=phone,
        phone_digits=phone_digits(phone),
    )


def _caller(client, inquiry):
    """Звонящий родственник: прежний контакт карточки с тем же номером или новый."""
    if inquiry.by_patient:
        return None
    # Без номера сопоставлять не с чем: пустой номер совпал бы с любым
    # контактом без телефона.
    existing = (
        client.contacts.filter(
            phone_digits=inquiry.digits,
            relationship=inquiry.relationship,
            name__iexact=inquiry.caller_name,
        ).first()
        if inquiry.digits
        else None
    )
    if existing:
        return existing
    contact = RelatedContact.objects.create(
        client=client,
        name=inquiry.caller_name,
        relationship=inquiry.relationship,
        phone=inquiry.phone,
        phone_digits=inquiry.digits,
    )
    client.version += 1
    client.save(update_fields=["version", "updated_at"])
    return contact


def register(
    actor,
    company_id,
    inquiry: Inquiry,
    *,
    branch,
    assignee=None,
    fallback,
    client=None,
    note,
    by_staff,
):
    """Обращение по заявке; вызывать в транзакции после проверки доступа.

    assignee — явный выбор сотрудника; иначе правило распределения, а если
    оно не задано — fallback.
    """
    client = client or _patient(actor, company_id, inquiry)
    caller = _caller(client, inquiry)
    lead = open_lead(
        actor,
        company_id,
        client,
        assignee=assignee or next_assignee(company_id, branch.pk) or fallback,
        branch=branch,
        title="Повторное обращение"
        if inquiry.profile.get("is_repeat") and inquiry.title == "Первичное обращение"
        else inquiry.title,
        profile={**inquiry.profile, "caller_id": caller.pk if caller else None},
        note=note,
        by_staff=by_staff,
    )
    if inquiry.comment:
        LeadActivity.objects.create(
            lead=lead, actor=actor, kind="comment", text=inquiry.comment
        )
    return lead


def fallback_assignee(company_id, author_id):
    """Ответственный за заявку извне без правила распределения: автор формы
    или канала, а если он отключён — владелец компании."""
    members = Membership.objects.filter(organization_id=company_id, is_active=True)
    member = members.filter(user_id=author_id).first() or (
        members.filter(role=Membership.Role.OWNER).first()
    )
    if member is None:
        raise ApiError("Канал временно не принимает заявки.", 503)
    return member


def default_branch(company_id):
    branch = (
        Branch.objects.filter(organization_id=company_id, is_active=True)
        .order_by("name", "pk")
        .first()
    )
    if branch is None:
        raise ApiError("Нет действующих филиалов. Восстановите филиал в настройках.")
    return branch


def _explicit_assignee(member, company_id, value):
    """«auto» — по правилу распределения, «me» или пусто — себе."""
    if value == "auto":
        return None
    if value in (None, "", "me") or str(value) == str(member.pk):
        return member
    if not can(member, Perm.ASSIGN_LEADS):
        raise ApiError("Менеджер может взять заявку себе или отдать по очереди.", 403)
    return company_assignee(company_id, value)


@transaction.atomic
def take_inquiry(actor, company_id, data):
    """Заявка по звонку, принятая сотрудником."""
    member = get_membership(actor, company_id, lock=True)
    inquiry = Inquiry.from_call(data)
    client = (
        find_client(member, identifier(data["client_id"]), lock=True)
        if data.get("client_id")
        else None
    )
    branch = (
        company_branch(company_id, data["branch_id"])
        if data.get("branch_id")
        else default_branch(company_id)
    )
    if client and "is_repeat" not in inquiry.profile:
        inquiry.profile["is_repeat"] = leads_for(member).filter(client=client).exists()
    return register(
        actor,
        company_id,
        inquiry,
        branch=branch,
        assignee=_explicit_assignee(member, company_id, data.get("assignee")),
        fallback=member,
        client=client,
        note="Заявка принята по звонку",
        by_staff=True,
    )


@transaction.atomic
def repeat_inquiry(member, lead_id, data):
    """Переносим выбранную переписку вместе с историей, оставляем прежний исход."""
    org = member.organization_id
    old = find_lead(member, lead_id, lock=True)
    require_version(old, data, "Обращение изменилось. Обновите список.")
    if old.stage.kind == "open" or not old.awaiting_reply_since:
        raise ApiError("Повторное обращение уже обработано.", 409)
    chat = (
        old.conversations.select_for_update()
        .filter(pk=identifier(data.get("chat_id")))
        .first()
    )
    if not chat or not chat.messages.filter(direction="in").exists():
        raise ApiError("Проверьте выбранный диалог.", 409)
    if old.contact_target == "caller" and not old.caller_id:
        raise ApiError("Уточните контактное лицо в предыдущем обращении.", 409)
    profile = {
        key: getattr(old, key)
        for key in (
            "language",
            "contact_target",
            "contact_hours",
            "preferred_channel",
            "addiction",
        )
    }
    profile["is_repeat"] = True
    profile["caller_id"] = str(old.caller_id) if old.caller_id else ""
    lead = open_lead(
        member.user,
        org,
        old.client,
        assignee=old.assignee if old.assignee.is_active else member,
        branch=company_branch(org, str(old.branch_id)),
        title="Повторное обращение",
        profile=profile,
        note=f"Повторное обращение из архива «{old.title}». Перенесён диалог {chat.get_source_display()}.",
    )
    lead.awaiting_reply_since = old.awaiting_reply_since
    lead.source = old.source
    lead.save(update_fields=["awaiting_reply_since", "source"])
    chat.lead = lead
    chat.save(update_fields=["lead", "updated_at"])
    old.awaiting_reply_since = None
    old.version += 1
    old.save(update_fields=["awaiting_reply_since", "version", "updated_at"])
    LeadActivity.objects.create(
        lead=old,
        actor=member.user,
        kind="changed",
        text=f"Диалог {chat.get_source_display()} с историей перенесён в повторное обращение {lead.pk}.",
    )
    return lead
