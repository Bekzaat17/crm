"""Резервирование выделенного экземпляра и проверка владельца сессии WAHA."""

import secrets

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from crm.core.errors import ApiError
from crm.intake.services import default_branch
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.services import company_branch

from . import waha
from .models import ChannelAccount
from .providers import kit_for, seal
from .services import MAX_CHANNELS, company_channels

WAHA = ChannelAccount.Provider.WAHA


def available(org):
    busy = set(
        ChannelAccount.objects.exclude(waha_slot=None).values_list(
            "waha_slot", flat=True
        )
    )
    return [
        name
        for name, node in waha.nodes().items()
        if name not in busy and node.organization in ("", str(org))
    ]


@transaction.atomic
def reserve(actor, org, data):
    get_membership(actor, org, Perm.MANAGE_INTAKE, lock=True)
    channels = company_channels(org)
    if (
        channels.filter(Q(is_active=True) | Q(waha_slot__isnull=False)).count()
        >= MAX_CHANNELS
    ):
        raise ApiError("Достигнут лимит каналов компании.", 409)
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [81003310])
    slots = available(org)
    if not slots:
        raise ApiError(
            "Нет свободного подключения WhatsApp. Обратитесь к администратору.", 409
        )
    branch = (
        company_branch(org, data["branch_id"])
        if data.get("branch_id")
        else default_branch(org)
    )
    account = ChannelAccount.objects.create(
        organization_id=org,
        created_by=actor,
        branch=branch,
        provider=WAHA,
        name="WhatsApp · " + branch.name[:100],
        waha_slot=slots[0],
        is_active=False,
        credentials=seal({"hook": secrets.token_hex(32)}),
        external_id="",
    )
    audit.record(org, actor, "channel.updated", account.pk)
    return account


def account_for(actor, org, pk):
    get_membership(actor, org, Perm.MANAGE_INTAKE)
    account = (
        company_channels(org)
        .filter(pk=pk, provider=WAHA, waha_slot__isnull=False)
        .first()
    )
    if not account:
        raise ApiError("Подключение не найдено.", 404)
    return account


@transaction.atomic
def sync_state(account, status, number=""):
    current = ChannelAccount.objects.select_for_update().get(pk=account.pk)
    if not current.waha_slot or current.waha_slot != account.waha_slot:
        raise ApiError("Подключение уже закрыто.", 409)
    error = ""
    if status == "WORKING":
        if number and connection.vendor == "postgresql":
            # Одновременная привязка одного телефона с разных узлов.
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [-int(number)])
        if not number:
            status = "STARTING"
        elif current.external_id and current.external_id != number:
            error = "Подключён другой номер. Отключите его и подключите исходный."
            status = "MISMATCH"
        elif (
            ChannelAccount.objects.filter(
                provider=WAHA, external_id=number, waha_slot__isnull=False
            )
            .exclude(pk=current.pk)
            .exists()
        ):
            status = "MISMATCH"
            error = "Этот номер уже подключён."
        else:
            if not current.external_id:
                from crm.conversations.models import Conversation

                from .models import ChatAlias

                # Возвращаем историю только для той же компании, филиала и номера.
                old = (
                    ChannelAccount.objects.filter(
                        organization_id=current.organization_id,
                        provider=WAHA,
                        external_id=number,
                        waha_slot=None,
                        branch_id=current.branch_id,
                    )
                    .order_by("-created_at")
                    .first()
                )
                if old:
                    Conversation.objects.filter(
                        account=old, organization_id=current.organization_id
                    ).update(account=current, auto_paused=True)
                    ChatAlias.objects.filter(account=old).update(account=current)
                audit.record(
                    current.organization_id,
                    current.created_by,
                    "channel.connected",
                    current.pk,
                )
            current.external_id = number
            current.name = "WhatsApp +" + number
    elif (
        status in ("FAILED", "STOPPED", "MISSING", "SCAN_QR_CODE")
        and current.external_id
    ):
        error = "Восстановите подключение WhatsApp."
    current.is_active = status == "WORKING"
    current.last_error = error
    current.last_checked = timezone.now()
    current.save(
        update_fields=["last_checked", "last_error", "is_active", "external_id", "name"]
    )
    return status, current


def locked(account):
    row = ChannelAccount.objects.select_for_update().get(pk=account.pk)
    if (
        not row.waha_slot
        or row.version != account.version
        or row.waha_slot != account.waha_slot
    ):
        raise ApiError("Сессия уже изменилась.", 409)
    return row


@transaction.atomic
def session(account, action):
    account = locked(account)
    kit = kit_for(account)
    client = kit.transport
    if action == "start":
        url = f"{settings.WAHA_CALLBACK}/api/channels/{account.pk}/webhook/"
        client.start(url, kit.credentials["hook"])
    info = client.session() or {}
    state = info.get("status", "MISSING")
    status, current = sync_state(account, state, waha.identity(info.get("me")))
    result = {
        "id": str(account.pk),
        "state": status,
        "number": current.external_id,
        "error": current.last_error,
    }
    if status == "SCAN_QR_CODE":
        result["qr"] = client.qr()
        if not ChannelAccount.objects.filter(
            pk=account.pk, waha_slot=account.waha_slot
        ).exists():
            raise ApiError("Подключение уже закрыто.", 409)
    return result


@transaction.atomic
def disconnect(actor, account):
    account = locked(account)
    # Никогда не переиспользуем адрес до успешного удаления именно нашей сессии.
    kit_for(account).transport.remove()
    with transaction.atomic():
        current = ChannelAccount.objects.select_for_update().get(pk=account.pk)
        current.waha_slot = None
        current.auto_reply = False
        current.is_active = False
        current.credentials = ""
        current.version += 1
        current.save()
        audit.record(account.organization_id, actor, "channel.updated", current.pk)


def monitor():
    """Проверяем владельца каждого узла. Сбои связи не освобождают слот."""
    from concurrent.futures import ThreadPoolExecutor

    from django.db import connections

    def check(account):
        try:
            check_node(account)
        finally:
            connections.close_all()

    accounts = ChannelAccount.objects.filter(provider=WAHA, waha_slot__isnull=False)
    if connection.vendor == "postgresql" and not connection.in_atomic_block:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(check, accounts))
    else:
        for account in accounts:
            check_node(account)


def check_node(account):
    from datetime import timedelta

    try:
        info = kit_for(account).transport.session() or {}
        state = info.get("status", "MISSING")
        if (
            not account.external_id
            and account.created_at < timezone.now() - timedelta(minutes=20)
            and state in ("SCAN_QR_CODE", "STOPPED", "FAILED", "MISSING")
        ):
            with transaction.atomic():
                current = locked(account)
                live = kit_for(current).transport.session() or {}
                if not current.external_id and live.get("status", "MISSING") in (
                    "SCAN_QR_CODE",
                    "STOPPED",
                    "FAILED",
                    "MISSING",
                ):
                    disconnect(current.created_by, current)
            return
        sync_state(account, state, waha.identity(info.get("me")))
    except ApiError:
        ChannelAccount.objects.filter(
            pk=account.pk, waha_slot=account.waha_slot
        ).update(
            is_active=False,
            last_error="Связь с WhatsApp потеряна. Проверьте номер.",
            last_checked=timezone.now(),
        )
