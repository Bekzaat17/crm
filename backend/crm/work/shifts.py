"""Передача своих открытых обращений по филиалу с подтверждением коллегой."""

from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.validation import identifier
from crm.events.bus import publish_many
from crm.events.types import EventType
from crm.notifications.services import notify
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.models import Membership
from crm.sales.models import Lead, LeadActivity
from crm.sales.services import company_branch

from .models import ShiftTransfer

LIFETIME = timedelta(hours=12)


def _leads(member):
    return Lead.objects.filter(
        organization_id=member.organization_id,
        assignee=member,
        stage__kind="open",
        branch__is_active=True,
    )


def _colleagues(member):
    return Membership.objects.filter(
        organization_id=member.organization_id, is_active=True, user__is_active=True
    ).exclude(pk=member.pk)


def overview(member):
    pending = (
        ShiftTransfer.objects.filter(
            organization_id=member.organization_id,
            status="pending",
            created_at__gt=timezone.now() - LIFETIME,
        )
        .filter(Q(sender=member) | Q(recipient=member))
        .select_related("sender__user", "recipient__user", "branch")
    )
    branches = (
        _leads(member)
        .values("branch_id", "branch__name")
        .annotate(n=Count("pk"))
        .order_by("branch__name")
    )
    return {
        "branches": [
            dict(id=str(b["branch_id"]), name=b["branch__name"], count=b["n"])
            for b in branches
        ],
        "staff": [
            dict(id=str(m.pk), name=m.user.name, branch=str(m.branch_id or ""))
            for m in _colleagues(member).select_related("user").order_by("user__name")
        ],
        "pending": [
            dict(
                id=str(p.pk),
                branch=p.branch.name,
                count=len(p.lead_ids),
                incoming=p.recipient_id == member.pk,
                name=p.sender.user.name
                if p.recipient_id == member.pk
                else p.recipient.user.name,
            )
            for p in pending
        ],
    }


def _notice(shift, user, text):
    notify(
        user,
        organization_id=shift.organization_id,
        kind="shift",
        dedup_key=f"shift:{shift.pk}:{shift.status}",
        text=text,
        url=f"/c/{shift.organization_id}",
        channels=[],
    )


@transaction.atomic
def offer(actor, company_id, data):
    member = get_membership(actor, company_id, lock=True)
    branch = company_branch(company_id, data.get("branch_id"))
    recipient = (
        _colleagues(member).filter(pk=identifier(data.get("recipient_id"))).first()
    )
    if not recipient or recipient.branch_id not in (None, branch.pk):
        raise ApiError("Выберите действующего сотрудника этого филиала.")
    pending = ShiftTransfer.objects.filter(
        sender=member, branch=branch, status="pending"
    )
    now = timezone.now()
    pending.filter(created_at__lte=now - LIFETIME).update(
        status="expired", resolved_at=now
    )
    if pending.exists():
        raise ApiError("По этому филиалу уже ожидается подтверждение.", 409)
    ids = [
        str(pk)
        for pk in _leads(member).filter(branch=branch).values_list("pk", flat=True)
    ]
    if not ids:
        raise ApiError("В этом филиале у вас нет открытых обращений.", 409)
    shift = ShiftTransfer.objects.create(
        organization_id=company_id,
        sender=member,
        recipient=recipient,
        branch=branch,
        lead_ids=ids,
    )
    audit.record(company_id, actor, "shift.pending", shift.pk)
    _notice(shift, recipient.user, "Вам предложили принять смену.")
    return len(ids)


@transaction.atomic
def resolve(actor, company_id, shift_id, action):
    member = get_membership(actor, company_id, lock=True)
    shift = (
        ShiftTransfer.objects.select_for_update()
        .filter(
            pk=shift_id,
            organization_id=company_id,
            status="pending",
            created_at__gt=timezone.now() - LIFETIME,
        )
        .first()
    )
    if not shift:
        raise ApiError("Передача уже завершена или истекла.", 409)
    if action not in ("cancel", "accept", "decline"):
        raise ApiError("Выберите действие.")
    if member.pk != (shift.sender_id if action == "cancel" else shift.recipient_id):
        raise ApiError("Передача недоступна.", 403)
    count = 0
    if action == "accept":
        if (
            not shift.sender.is_active
            or member.branch_id not in (None, shift.branch_id)
            or not shift.branch.is_active
        ):
            raise ApiError("Доступ или филиал изменился. Отклоните передачу.", 409)
        rows = (
            _leads(shift.sender)
            .filter(branch_id=shift.branch_id, pk__in=shift.lead_ids)
            .order_by("pk")
            .select_for_update(of=("self",))
        )
        leads = list(rows)
        for lead in leads:
            lead.assignee = member
            lead.version += 1
        publish_many(
            EventType.LEAD_ASSIGNED,
            organization_id=company_id,
            subject_ids=[lead.pk for lead in leads],
            actor=actor,
            data={"previous_assignee_id": shift.sender_id, "assignee_id": member.pk},
        )
        count = len(leads)
        Lead.objects.bulk_update(leads, ["assignee", "version"], batch_size=300)
        LeadActivity.objects.bulk_create(
            [
                LeadActivity(
                    lead=lead,
                    actor=actor,
                    kind="changed",
                    text=f"Смена: {shift.sender.user.name} → {member.user.name}",
                )
                for lead in leads
            ]
        )
    shift.status = action
    shift.resolved_at = timezone.now()
    shift.save(update_fields=["status", "resolved_at"])
    audit.record(company_id, actor, f"shift.{action}", shift.pk)
    _notice(
        shift,
        shift.recipient.user if action == "cancel" else shift.sender.user,
        {
            "cancel": "Передача смены отменена.",
            "accept": "Смена принята.",
            "decline": "Передача смены отклонена.",
        }[action],
    )
    return count
