"""Досье обращения для модели: профиль, история и переписка — обезличенно."""

from django.db.models import F

from crm.conversations.models import Message
from crm.core.errors import ApiError
from crm.sales.models import Lead

from .redaction import Redactor

MAX_ACTIVITIES = 60
MAX_MESSAGES = 120
MAX_CHARS = 40_000
HISTORY_KINDS = ("created", "comment", "changed", "call", "task", "transcript")


def redactor_for(lead: Lead) -> Redactor:
    names = {lead.client.name: "Пациент"}
    for contact in lead.client.contacts.all():
        names[contact.name] = contact.relationship or "Родственник"
    return Redactor(names)


def _profile(lead):
    lines = [
        f"Этап: {lead.stage.name}",
        f"Источник: {lead.source or 'не указан'}",
        f"Кто обращается: "
        f"{lead.caller.relationship if lead.caller_id else 'сам пациент'}",
    ]
    if lead.addiction:
        lines.append(f"Вид зависимости: {lead.get_addiction_display()}")
    if lead.readiness:
        lines.append(f"Готовность пациента: {lead.get_readiness_display()}")
    if lead.urgent:
        lines.append("Отмечено как срочное")
    return lines


def _history(lead):
    activities = lead.activities.filter(kind__in=HISTORY_KINDS).order_by("-created_at")[
        :MAX_ACTIVITIES
    ]
    return [
        f"{a.created_at:%d.%m %H:%M} — {a.text}" for a in reversed(list(activities))
    ]


def one_line(text):
    return " ".join(text.splitlines())


def _messages(lead, chat_id=None):
    messages = (
        Message.objects.filter(
            conversation__lead=lead, **({"conversation_id": chat_id} if chat_id else {})
        )
        .exclude(text="")
        # Сообщения без времени (Instagram) — не «самые новые»: в PostgreSQL
        # NULL при сортировке по убыванию оказался бы первым.
        .order_by(F("sent_at").desc(nulls_last=True), "-created_at", "-position")[
            :MAX_MESSAGES
        ]
    )
    return [
        f"{'Клиент' if m.direction == Message.Direction.INCOMING else 'Центр'}: {one_line(m.text)}"
        for m in reversed(list(messages))
    ]


def _tail(lines, budget, *, messages=False):
    """Последние строки в пределах budget символов: старые отбрасываются."""
    if messages and lines and len(lines[-1]) + 1 > budget:
        raise ApiError("Последнее сообщение слишком длинное. Ответьте лично.", 409)
    kept = []
    for line in reversed(lines):
        budget -= len(line) + 1
        if budget < 0:
            break
        kept.append(line)
    return list(reversed(kept))


def lead_dossier(lead: Lead, transcript: str = "", *, chat_id=None, draft=False) -> str:
    """Текст для модели. Профиль и расшифровка целиком; история и переписка
    при превышении объёма теряют самые старые записи."""
    redact = redactor_for(lead)
    transcript = one_line(transcript)
    if len(transcript) > MAX_CHARS // 2:
        raise ApiError("Расшифровка превышает лимит разбора.", 409)
    share = (MAX_CHARS - len(transcript)) // 2
    if draft:
        lines = _tail(_messages(lead, chat_id), 8000, messages=True)
        return redact("\n".join(lines))
    sections = [
        ("Профиль обращения", _profile(lead)),
        ("История в CRM", _tail(_history(lead), share)),
        (
            "Переписка в мессенджере",
            _tail(_messages(lead, chat_id), share, messages=True),
        ),
        ("Расшифровка звонка", [transcript] if transcript else []),
    ]
    text = "\n\n".join(
        f"## {title}\n" + "\n".join(lines) for title, lines in sections if lines
    )
    return redact(text)
