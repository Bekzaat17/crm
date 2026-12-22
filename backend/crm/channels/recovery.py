"""Сверка личных чатов NOWEB. Сеть вне транзакций, запись под арендой канала."""

import json
import logging
import time
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q

from crm.conversations.models import Message
from crm.core.crypto import decrypt, encrypt
from crm.core.errors import ApiError
from crm.core.tokens import digest

from . import waha
from .models import ChannelAccount, HistoryItem
from .providers import Inbound, kit_for

PAGE = 50
OVERLAP = 900
logger = logging.getLogger(__name__)


def restart_from(old):
    state = old.recovery
    return dict(
        since=state.get("since", int(old.created_at.timestamp())),
        through=state.get("through"),
        restored=state.get("restored", 0),
        review=state.get("review")
        or "После повторного QR сверьте доступную историю с телефоном.",
    )


def update_waiting(lead, chat, item):
    # Старое сообщение не должно заново открыть уже отвеченный диалог.
    msgs = Message.objects.filter(conversation__lead=lead, sent_at__isnull=False)
    replies = msgs.filter(direction="out").filter(
        Q(delivery__isnull=True)
        | Q(delivery__status="sent", delivery__automatic_for=None)
    )
    last = replies.order_by("-sent_at").values_list("sent_at", flat=True).first()
    incoming = msgs.filter(direction="in")
    if last:
        incoming = incoming.filter(sent_at__gt=last)
    waiting = incoming.order_by("sent_at").values_list("sent_at", flat=True).first()
    if waiting and (
        lead.awaiting_reply_since is None or waiting < lead.awaiting_reply_since
    ):
        lead.awaiting_reply_since = waiting
    elif last and lead.awaiting_reply_since and lead.awaiting_reply_since <= last:
        lead.awaiting_reply_since = waiting
    if item.outgoing:
        chat.auto_paused = True
        if (
            not lead.first_response_at
            and msgs.filter(direction="in", sent_at__lt=item.sent_at).exists()
        ):
            lead.first_response_at = max(item.sent_at, lead.created_at)
    lead.save(
        update_fields=[
            "first_response_at",
            "awaiting_reply_since",
            "deferred_until",
            "updated_at",
        ]
    )
    chat.save(update_fields=["auto_paused", "updated_at"])


def current(account, token=None):
    row = ChannelAccount.objects.select_for_update().get(pk=account.pk)
    if (
        not row.is_active
        or not row.waha_slot
        or not row.external_id
        or any(
            getattr(row, k) != getattr(account, k)
            for k in (
                "version",
                "organization_id",
                "branch_id",
                "external_id",
                "waha_slot",
            )
        )
        or (token and row.recovery.get("token") != token)
    ):
        raise ApiError("Подключение изменилось.", 409)
    return row


@transaction.atomic
def claim(account):
    row = current(account)
    state = row.recovery
    now = int(time.time())
    if state.get("until", 0) > now or state.get("retry", 0) > now:
        return None
    state.setdefault("since", int(row.created_at.timestamp()))
    if "end" not in state:
        # Регулярно перечитываем и поздно появившиеся записи.
        deep = now - state.get("deep", 0) > 21600
        start = max(
            state["since"],
            (state.get("through") or state["since"]) - (86400 if deep else OVERLAP),
        )
        # После длительного обрыва телефон может синхронизироваться позже WAHA.
        if state.get("repeat_at") and now >= state["repeat_at"]:
            start = min(start, state.pop("repeat_start"))
            state.pop("repeat_at")
        elif (
            not state.get("repeat_at")
            and now - (state.get("through") or state["since"]) > OVERLAP
        ):
            state.update(repeat_at=now + 300, repeat_start=start)
        if deep and state.get("gap_floor"):
            start = min(start, state.pop("gap_floor"))
        if now - (state.get("through") or state["since"]) > 86400:
            state["gap_floor"] = start
        if start > now - 5:
            return None
        state.update(start=start, end=now - 5, offset=0, applying=False, wide=deep)
    state.update(token=uuid4().hex, until=now + 120)
    row.save(update_fields=["recovery"])
    return state


def verify(client, account, info=None):
    if info is None:
        info = client.session() or {}
    if (
        info.get("status") != "WORKING"
        or waha.identity(info.get("me")) != account.external_id
    ):
        raise ApiError("Проверьте подключённый номер.", 409)
    if ((info.get("config") or {}).get("noweb") or {}).get("store", {}).get(
        "enabled"
    ) is not True:
        raise ApiError(
            "Хранение истории выключено. Сверьте чат с телефоном до повторной привязки.",
            422,
        )


def decode(kit, msg, state):
    if (
        not isinstance(msg, dict)
        or type(msg.get("timestamp")) is not int
        or not state["start"] <= msg["timestamp"] <= state["end"]
    ):
        raise ApiError("WAHA вернул неверный период.", 502)
    if msg.get("fromMe") and msg.get("source") == "api":
        return None
    if msg.get("fromMe") and not msg.get("source"):
        msg = {**msg, "source": "app"}
    items = kit.parse({"event": "message.any", "session": "default", "payload": msg})
    if not items:
        if (
            not msg.get("participant")
            and str(msg.get("from", "")).endswith(("@c.us", "@lid", "@s.whatsapp.net"))
            and (msg.get("body") or msg.get("hasMedia"))
        ):
            state["review"] = (
                "Часть сообщений не удалось распознать. Сверьте переписку на телефоне."
            )
        return None
    return items[0]


@transaction.atomic
def stage(account, token, rows, kit):
    row = current(account, token)
    state = row.recovery
    if rows:
        state["page_count"] = state.get("page_count", 0) + 1
        fingerprint = digest(
            json.dumps([m.get("id") if isinstance(m, dict) else None for m in rows])
        )
        if state.get("page") == fingerprint:
            raise ApiError("WAHA повторил страницу.", 502)
        batch = []
        # Не расшифровываем сохранённую историю заново при каждом опросе.
        native_ids = [
            msg["id"]
            for msg in rows
            if isinstance(msg, dict) and isinstance(msg.get("id"), str)
        ]
        known = set(
            Message.objects.filter(
                conversation__account=row, external_id__in=native_ids
            ).values_list("external_id", flat=True)
        )
        for msg in rows:
            item = decode(kit, msg, state)
            if item and (item.lid or item.external_id not in known):
                batch.append(
                    HistoryItem(
                        account=row,
                        stamp=msg["timestamp"],
                        outgoing=item.outgoing,
                        key=digest(item.external_id),
                        payload=encrypt(
                            json.dumps(
                                {
                                    **asdict(item),
                                    "confirmed_phone": msg.get("source") == "app",
                                },
                                default=str,
                                ensure_ascii=False,
                            )
                        ),
                    )
                )
        HistoryItem.objects.bulk_create(batch, ignore_conflicts=True)
        state["chain"] = digest(state.get("chain", "") + fingerprint)
        state.update(offset=state["offset"] + len(rows), page=fingerprint)
    else:
        # При смещении страниц дождёмся двух одинаковых проходов.
        chain = state.pop("chain", "")
        if (state.pop("page_count", 0) > 1 or "previous" in state) and state.get(
            "previous"
        ) != chain:
            state.update(offset=0, previous=chain)
            state["passes"] = state.get("passes", 0) + 1
            if state["passes"] > 3:
                state["review"] = (
                    "История меняется во время сверки. Проверьте период на телефоне."
                )
            state.pop("page", None)
        else:
            state.pop("previous", None)
            state.pop("passes", None)
            state["applying"] = True
    row.save(update_fields=["recovery"])
    return state


@transaction.atomic
def apply_page(account, token):
    from .services import accept

    row = current(account, token)
    state = row.recovery
    items = list(row.history_items.order_by("stamp", "outgoing", "-pk")[:PAGE])
    for record in items:
        values = json.loads(decrypt(record.payload))
        confirmed_phone = values.pop("confirmed_phone", False)
        values["sent_at"] = datetime.fromtimestamp(record.stamp, UTC)
        item = Inbound(**values)
        if (
            item.outgoing
            and not confirmed_phone
            and row.deliveries.filter(
                status__in=["sending", "unknown"],
                message__conversation__external_id=item.chat_id,
                message__text=item.text,
                dispatch_started__gte=item.sent_at - timedelta(minutes=2),
                dispatch_started__lte=item.sent_at + timedelta(minutes=2),
            ).exists()
        ):
            state["review"] = (
                "Есть отправка без подтверждения. Проверьте чат на телефоне."
            )
            continue
        if accept(row, item, recovered=True):
            state["restored"] = state.get("restored", 0) + 1
    row.history_items.filter(pk__in=[r.pk for r in items]).delete()
    if len(items) < PAGE:
        state["through"] = state["end"]
        if state["wide"]:
            state["deep"] = state["end"]
        for key in (
            "end",
            "start",
            "page",
            "offset",
            "applying",
            "wide",
            "error",
            "retry",
            "failures",
        ):
            state.pop(key, None)
    row.save(update_fields=["recovery"])
    return state


def recover(account, info=None):
    token = None
    error = ""
    try:
        state = claim(account)
        if not state:
            return
        token = state["token"]
        kit = kit_for(account)
        client = kit.transport
        verify(client, account, info)
        deadline = time.monotonic() + 12
        for step in range(12):
            if step and time.monotonic() >= deadline:
                break
            if state["applying"]:
                state = apply_page(account, token)
                if "end" not in state:
                    break
            else:
                rows = client.history(
                    state["start"], state["end"], state["offset"], PAGE
                )
                verify(client, account)
                state = stage(account, token, rows, kit)
    except ApiError as exc:
        error = (
            exc.message
            if exc.status == 422
            else "Сверка прервана. CRM повторит попытку автоматически."
        )
    except Exception as exc:
        logger.warning("WAHA history %s: %s", account.pk, type(exc).__name__)
        error = "Ошибка обработки истории. Проверьте состояние канала."
    finally:
        if token:
            with transaction.atomic():
                row = (
                    ChannelAccount.objects.select_for_update()
                    .filter(pk=account.pk, waha_slot=account.waha_slot)
                    .first()
                )
                if row and row.recovery.get("token") == token:
                    state = row.recovery
                    state.pop("token", None)
                    state.pop("until", None)
                    if error:
                        failures = min(6, state.get("failures", 0) + 1)
                        state.update(
                            error=error,
                            failures=failures,
                            retry=int(time.time()) + 30 * 2**failures,
                        )
                    row.save(update_fields=["recovery"])
