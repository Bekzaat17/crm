"""ИИ-помощник (Facade): единая точка входа для кабинета.

Скрывает выбор провайдера, согласие компании на внешнюю обработку, очередь и
хранение аудио. Сотрудник работает только с обращениями, которые видит.
"""

import base64
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured
from django.db import transaction

from crm.core.crypto import encrypt
from crm.core.errors import ApiError
from crm.organizations import audit
from crm.organizations.context import get_membership
from crm.organizations.permissions import Perm
from crm.sales.selectors import find_lead

from . import billing, credits, router
from .factory import AssistantConfig, ProviderKit, kit_for
from .models import AssistantRun, AssistantSettings

MAX_AUDIO_BYTES = 20 * 1024 * 1024
AUDIO_TYPES = (".mp3", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".webm", ".mp4")
ACTIVE = (
    AssistantRun.Status.PENDING,
    AssistantRun.Status.SENDING,
    AssistantRun.Status.RETRY,
)


def configured_kit() -> ProviderKit | None:
    try:
        return kit_for(AssistantConfig.from_settings())
    except ImproperlyConfigured:
        return None


def settings_for(company_id) -> AssistantSettings:
    return AssistantSettings.objects.filter(organization_id=company_id).first() or (
        AssistantSettings(organization_id=company_id)
    )


@dataclass(frozen=True)
class Availability:
    kit: ProviderKit | None
    settings: AssistantSettings

    def for_kind(self, kind):
        return Availability(router.resolve(self.settings, kind), self.settings)

    def permitted(self, kind):
        return kind in billing.grants(self.settings.organization_id, self.kit)

    @property
    def analysis(self):
        """Можно ли сейчас отправить историю в модель."""
        return bool(
            self.kit
            and self.settings.enabled
            and self.permitted("analysis")
            and (not self.kit.external or self.settings.allow_external)
        )

    @property
    def drafts(self):
        return bool(
            self.kit
            and self.settings.consultant_enabled
            and self.permitted("draft")
            and (not self.kit.external or self.settings.allow_external)
        )

    @property
    def calls(self):
        return bool(
            self.kit
            and self.settings.features.get(
                "call", not self.kit.external and self.settings.enabled
            )
            and self.permitted("call")
            and (not self.kit.external or self.settings.allow_external)
            and self.kit.transcriber() is not None
        )

    def require(self, kind):
        if self.kit is None:
            raise ApiError("ИИ-помощник не настроен на сервере CRM.", 503)
        enabled = (
            self.settings.consultant_enabled
            if kind == AssistantRun.Kind.DRAFT
            else self.settings.enabled
        )
        if kind == "call" and self.kit.transcriber() is None:
            raise ApiError("Распознавание звонков не настроено на сервере CRM.", 503)
        if kind not in ("analysis", "draft"):
            enabled = self.settings.features.get(
                kind, kind == "call" and self.settings.enabled and not self.kit.external
            )
        if kind == "background" and not (
            self.settings.enabled
            and self.analysis
            and self.settings.feature_limits.get("background", 0) > 0
        ):
            raise ApiError(
                "Для авторазбора включите ассистента и задайте отдельный лимит.", 409
            )
        if not enabled:
            raise ApiError("ИИ-помощник выключен в настройках компании.", 409)
        if self.kit.external and not self.settings.allow_external:
            raise ApiError(
                "Провайдер ИИ внешний: владелец или администратор должен "
                "разрешить отправку обезличенной истории в настройках.",
                409,
            )
        if not self.permitted(kind):
            raise ApiError("Функция недоступна по тарифу центра.", 409)
        if kind == AssistantRun.Kind.CALL and not self.calls:
            raise ApiError("Распознавание звонков не настроено на сервере CRM.", 503)


def availability(company_id, kind="analysis") -> Availability:
    cfg = settings_for(company_id)
    return Availability(router.resolve(cfg, kind), cfg)


@transaction.atomic
def update_settings(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_AI, lock=True)
    current = credits.lock_account(company_id)
    if data.get("version") != current.version:
        raise ApiError("Настройки изменились. Обновите страницу.", 409)
    for key in credits.LIMITS:
        if key in data:
            if type(data[key]) is not int or not 0 <= data[key] <= 1000000:
                raise ApiError("Укажите целое число кредитов от 0 до 1 000 000.")
            setattr(current, key, data[key])
    for flag in ("enabled", "consultant_enabled", "allow_external"):
        if flag in data:
            if not isinstance(data[flag], bool):
                raise ApiError("Некорректное значение настройки.")
            setattr(current, flag, data[flag])
    for field in ("features", "feature_limits"):
        if field not in data:
            continue
        updates = data[field]
        if not isinstance(updates, dict):
            raise ApiError("Проверьте функции ИИ.")
        for key, value in updates.items():
            if (
                key not in billing.FEATURES
                or (field == "features" and type(value) is not bool)
                or (
                    field == "feature_limits"
                    and (type(value) is not int or not 0 <= value <= 1000000)
                )
            ):
                raise ApiError("Проверьте лимиты функций.")
        setattr(current, field, {**getattr(current, field), **updates})
    if "knowledge" in data:
        from .knowledge import validate

        current.knowledge = validate(company_id, data["knowledge"])
    if (
        current.features.get("background")
        and current.enabled
        and not current.feature_limits.get("background")
    ):
        raise ApiError("Укажите месячный лимит для авторазбора или отключите его.")
    current.version += 1
    current.save()
    if "knowledge" in data or "features" in data:
        from .semantic import publish

        transaction.on_commit(lambda: publish(company_id, current.version), robust=True)
    audit.record(company_id, actor, "assistant.updated")
    return current


def context_stamp(lead):
    from crm.conversations.models import Message

    return str(
        Message.objects.filter(conversation__lead=lead)
        .order_by("-created_at", "-pk")
        .values_list("pk", flat=True)
        .first()
        or ""
    )


def confirm_quote(pricing, credits):
    if pricing["paid"] and (type(credits) is not int or credits != pricing["credits"]):
        raise ApiError("Подтвердите актуальную стоимость. Обновите страницу.", 409)


def action_key(
    org, actor, kind, operation, quote, lead=None, chat=None, audio=None, *, kit
):
    """Сериализовано блокировкой счёта. Повтор возвращает исходное задание."""
    from uuid import UUID, uuid5

    from crm.core.crypto import decrypt
    from crm.core.tokens import digest

    if not kit.metered and not operation:
        return {}, None
    try:
        key = uuid5(UUID(str(org)), f"action:{actor.pk}:{UUID(str(operation))}")
    except ValueError:
        raise ApiError("Обновите приложение для защищённой оплаты ИИ.", 409)
    media = digest(decrypt(audio)) if audio else ""
    stamp = digest(f"{kind}:{lead}:{getattr(chat, 'pk', None)}:{quote}:{media}")
    existing = AssistantRun.objects.filter(
        organization_id=org, requested_by=actor, operation=key
    ).first()
    if existing and existing.request_hash != stamp:
        raise ApiError("Данные операции изменились.", 409)
    return dict(operation=key, request_hash=stamp), existing


def _enqueue(actor, company_id, lead_id, kind, *, quote=None, operation=None, **fields):
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id, lock=True)
    settings = credits.lock_account(company_id)
    kit = router.resolve(settings, kind)
    Availability(kit, settings).require(kind)
    keys, existing = action_key(
        company_id,
        actor,
        kind,
        operation,
        quote,
        lead.pk,
        fields.get("chat"),
        fields.get("audio"),
        kit=kit,
    )
    if existing:
        return existing
    if (
        kind == "analysis"
        and lead.assistant_runs.filter(
            kind="background", status__in=ACTIVE, context_stamp=context_stamp(lead)
        ).exists()
    ):
        raise ApiError("Авторазбор уже выполняется. Дождитесь результата.", 409)
    # Пока предыдущий разбор этого вида не завершён, новый не ставится:
    # повторное нажатие возвращает тот же разбор, а новую запись звонка
    # просим прислать позже, чтобы не потерять её молча.
    pending = lead.assistant_runs.filter(
        kind=kind, chat=fields.get("chat"), status__in=ACTIVE
    ).first()
    if pending and kind == AssistantRun.Kind.CALL:
        raise ApiError("Предыдущая запись ещё разбирается. Дождитесь результата.", 409)
    if pending and keys:
        raise ApiError("Запрос уже обрабатывается.", 409)
    if pending:
        return pending
    pricing = billing.price(kit, kind, fields.get("seconds", 0))
    confirm_quote(pricing, quote)
    run = AssistantRun.objects.create(
        settings_version=settings.version,
        source_version=lead.version,
        credits=pricing["credits"],
        pricing=pricing,
        context_stamp=context_stamp(lead),
        organization_id=company_id,
        lead=lead,
        requested_by=actor,
        kind=kind,
        **keys,
        **fields,
    )
    credits.reserve(run, settings)
    return run


@transaction.atomic
def request_chat(actor, company_id, lead_id, chat, kind, quote=None, operation=None):
    from .chat import check_chat

    if kind not in (AssistantRun.Kind.DRAFT, AssistantRun.Kind.ANALYSIS):
        raise ApiError("Неизвестное действие.")
    check_chat(chat, lead_id, kind)
    return _enqueue(
        actor, company_id, lead_id, kind, chat=chat, quote=quote, operation=operation
    )


@transaction.atomic
def request_analysis(
    actor, company_id, lead_id, kind="analysis", quote=None, operation=None
):
    if kind not in ("quality", "analysis"):
        raise ApiError("Неизвестный вид анализа.")
    return _enqueue(actor, company_id, lead_id, kind, quote=quote, operation=operation)


@transaction.atomic
def summary(actor, org, quote=None, operation=None):
    get_membership(actor, org, Perm.MANAGE_AI)
    cfg = credits.lock_account(org)
    kit = router.resolve(cfg, "summary")
    Availability(kit, cfg).require("summary")
    keys, existing = action_key(org, actor, "summary", operation, quote, kit=kit)
    if existing:
        return existing
    pending = AssistantRun.objects.filter(
        organization_id=org, kind="summary", status__in=ACTIVE
    ).first()
    if pending and keys:
        raise ApiError("Запрос уже обрабатывается.", 409)
    if pending:
        return pending
    pricing = billing.price(kit, "summary")
    confirm_quote(pricing, quote)
    run = AssistantRun.objects.create(
        organization_id=org,
        requested_by=actor,
        kind="summary",
        settings_version=cfg.version,
        **keys,
        pricing=pricing,
        credits=pricing["credits"],
    )
    credits.reserve(run, cfg)
    return run


def _audio(upload, kit):
    if upload is None:
        raise ApiError("Прикрепите запись звонка.")
    name = (upload.name or "call").rsplit("/", 1)[-1][:200]
    if not name.lower().endswith(AUDIO_TYPES):
        raise ApiError("Поддерживаются записи mp3, m4a, wav, ogg, opus и webm.")
    if upload.size > MAX_AUDIO_BYTES:
        raise ApiError("Запись больше 20 МБ. Сократите или сожмите её.", 413)
    content = upload.read()
    seconds = 0
    if kit and kit.metered:
        from .audio import normalize

        content, seconds = normalize(content)
        name = "call.wav"
    return name, encrypt(base64.b64encode(content).decode()), seconds


@transaction.atomic
def request_call_analysis(
    actor, company_id, lead_id, upload, operation=None, quote=None
):
    name, audio, seconds = _audio(upload, availability(company_id, "call").kit)
    return _enqueue(
        actor,
        company_id,
        lead_id,
        AssistantRun.Kind.CALL,
        audio=audio,
        operation=operation,
        quote=quote,
        audio_name=name,
        seconds=seconds,
    )


def lead_runs(actor, company_id, lead_id, limit=5):
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id)
    return list(
        lead.assistant_runs.exclude(kind=AssistantRun.Kind.DRAFT).order_by(
            "-created_at"
        )[:limit]
    )
