"""Изменение обращения по полям (Strategy).

Каждое правило отвечает за одно поле: проверяет вход, применяет изменение и
возвращает строку для истории. Новое редактируемое поле добавляется классом
в LEAD_FIELD_RULES, без правки update_lead.
"""

from dataclasses import dataclass
from typing import Protocol

from django.db.models import TextChoices

from crm.core.errors import ApiError
from crm.core.validation import (
    clean_text,
    identifier,
    optional,
    optional_aware_datetime,
)
from crm.organizations.models import Membership
from crm.organizations.permissions import Perm, require

from .models import (
    Addiction,
    Channel,
    Client,
    Language,
    Lead,
    PipelineStage,
    Readiness,
    Recipient,
    RelatedContact,
)
from .pipeline import find_stage
from .sources import clean_source


@dataclass(frozen=True)
class ChangeContext:
    member: Membership | None  # нет у заявок извне: правила профиля его не используют
    company_id: object
    resolve_assignee: object  # callable(company_id, value) -> Membership


class LeadFieldRule(Protocol):
    def apply(self, lead: Lead, data: dict, ctx: ChangeContext) -> list[str]: ...


class StageRule:
    """Переход в активный этап воронки компании; отказ требует причины."""

    def apply(self, lead, data, ctx):
        stage = lead.stage
        if "stage" in data and str(data["stage"]) != str(lead.stage_id):
            stage = find_stage(ctx.company_id, data["stage"])
        reason = (
            optional(data, "refusal_reason", 500)
            if "refusal_reason" in data
            else lead.refusal_reason
        )
        refused = stage.kind == PipelineStage.Kind.REFUSED
        if refused and not reason:
            raise ApiError("Укажите причину отказа.")
        changes = []
        if stage.pk != lead.stage_id:
            changes.append(f"Этап: {lead.stage.name} → {stage.name}")
        if refused and reason != lead.refusal_reason:
            changes.append(f"Причина отказа: {reason}")
        lead.stage = stage
        lead.refusal_reason = reason if refused else ""
        return changes


class AssigneeRule:
    def apply(self, lead, data, ctx):
        if "assignee_id" not in data or str(data["assignee_id"]) == str(
            lead.assignee_id
        ):
            return []
        require(ctx.member, Perm.ASSIGN_LEADS)
        lead.assignee = ctx.resolve_assignee(ctx.company_id, data["assignee_id"])
        return [f"Ответственный: {lead.assignee.user.name}"]


class NextContactRule:
    def apply(self, lead, data, ctx):
        if "next_contact_at" not in data:
            return []
        value = optional_aware_datetime(
            data["next_contact_at"], "Укажите дату и время с часовым поясом."
        )
        if value == lead.next_contact_at:
            return []
        lead.next_contact_at = value
        return ["Обновлено время следующего контакта"]


@dataclass(frozen=True)
class TextRule:
    field: str
    label: str
    max_length: int
    required: bool
    history: str

    def apply(self, lead, data, ctx):
        if self.field not in data:
            return []
        value = (
            clean_text(data[self.field], self.label, self.max_length)
            if self.required
            else optional(data, self.field, self.max_length)
        )
        if value == getattr(lead, self.field):
            return []
        setattr(lead, self.field, value)
        return [self.history]


class SourceRule:
    """Источник из справочника компании; прежнее значение можно не менять,
    даже если источник уже в архиве."""

    def apply(self, lead, data, ctx):
        if "source" not in data:
            return []
        raw = data["source"]
        if isinstance(raw, str) and raw.strip().casefold() == lead.source.casefold():
            return []
        value = clean_source(ctx.company_id, raw)
        if value == lead.source:
            return []
        lead.source = value
        return [f"Источник: {value or 'не указан'}"]


class CallerRule:
    """Кто обращается: контактное лицо из карточки этого же клиента."""

    def apply(self, lead, data, ctx):
        if "caller_id" not in data:
            return []
        value = data["caller_id"]
        caller = None
        if value not in (None, ""):
            caller = RelatedContact.objects.filter(
                pk=identifier(value), client_id=lead.client_id
            ).first()
            if caller is None:
                raise ApiError("Контактное лицо не найдено в карточке клиента.")
        if (caller.pk if caller else None) == lead.caller_id:
            return []
        if lead.contact_target == "caller" and "contact_target" not in data:
            raise ApiError(
                "При смене контактного лица уточните, с кем можно связаться."
            )
        lead.caller = caller
        who = f"{caller.name} ({caller.relationship})" if caller else "сам клиент"
        return [f"Обращается: {who}"]


class ReferrerRule:
    """Кто порекомендовал центр: другой клиент этой же компании."""

    def apply(self, lead, data, ctx):
        if "referrer_id" not in data:
            return []
        value = data["referrer_id"]
        referrer = None
        if value not in (None, ""):
            referrer = (
                Client.objects.filter(
                    pk=identifier(value), organization_id=ctx.company_id
                )
                .exclude(pk=lead.client_id)
                .first()
            )
            if referrer is None:
                raise ApiError("Выпускник не найден в этой компании.")
        if (referrer.pk if referrer else None) == lead.referrer_id:
            return []
        lead.referrer = referrer
        return [f"Рекомендовал: {referrer.name}" if referrer else "Рекомендатель снят"]


@dataclass(frozen=True)
class ChoiceRule:
    """Значение из перечня (вид зависимости, готовность пациента)."""

    field: str
    label: str
    choices: type[TextChoices]

    def apply(self, lead, data, ctx):
        if self.field not in data:
            return []
        value = data[self.field]
        if value != "" and value not in self.choices.values:
            raise ApiError(f"Выберите значение поля «{self.label}» из списка.")
        if value == getattr(lead, self.field):
            return []
        setattr(lead, self.field, value)
        label = self.choices(value).label if value else "Не указано"
        return [f"{self.label}: {label}"]


@dataclass(frozen=True)
class FlagRule:
    field: str
    on: str
    off: str

    def apply(self, lead, data, ctx):
        if self.field not in data:
            return []
        value = data[self.field]
        if not isinstance(value, bool):
            raise ApiError("Отметка должна быть логическим значением.")
        if value == getattr(lead, self.field):
            return []
        setattr(lead, self.field, value)
        return [self.on if value else self.off]


# Профиль обращения рехаба: задаётся при создании и меняется в карточке.
PROFILE_RULES: tuple[LeadFieldRule, ...] = (
    SourceRule(),
    CallerRule(),
    ReferrerRule(),
    ChoiceRule("language", "Язык", Language),
    ChoiceRule("preferred_channel", "Канал связи", Channel),
    ChoiceRule("contact_target", "С кем можно связываться", Recipient),
    TextRule(
        "contact_hours", "Удобное время", 80, False, "Изменено удобное время связи"
    ),
    ChoiceRule("addiction", "Вид зависимости", Addiction),
    ChoiceRule("readiness", "Готовность пациента", Readiness),
    FlagRule("is_repeat", "Повторное обращение", "Снята отметка повторного обращения"),
    FlagRule("relapse", "Обращение после срыва", "Снята отметка обращения после срыва"),
    FlagRule("urgent", "Отмечено как срочное", "Снята отметка срочности"),
)

LEAD_FIELD_RULES: tuple[LeadFieldRule, ...] = (
    StageRule(),
    AssigneeRule(),
    NextContactRule(),
    TextRule("title", "Название обращения", 240, True, "Обновлено название обращения"),
    *PROFILE_RULES,
)


def apply_changes(lead, data, ctx, rules=LEAD_FIELD_RULES):
    changes = []
    for rule in rules:
        changes.extend(rule.apply(lead, data, ctx))
    if (
        lead.contact_target == "caller"
        and not lead.caller_id
        and ("contact_target" in data or "caller_id" in data)
    ):
        raise ApiError("Выберите контактное лицо для связи.")
    return changes
