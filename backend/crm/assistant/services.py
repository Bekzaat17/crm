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

    @property
    def analysis(self):
        """Можно ли сейчас отправить историю в модель."""
        return bool(
            self.kit
            and self.settings.enabled
            and (not self.kit.external or self.settings.allow_external)
        )

    @property
    def calls(self):
        return self.analysis and self.kit.transcriber() is not None

    def require(self, kind):
        if self.kit is None:
            raise ApiError("ИИ-помощник не настроен на сервере CRM.", 503)
        if not self.settings.enabled:
            raise ApiError("ИИ-помощник выключен в настройках компании.", 409)
        if self.kit.external and not self.settings.allow_external:
            raise ApiError(
                "Провайдер ИИ внешний: владелец или администратор должен "
                "разрешить отправку обезличенной истории в настройках.",
                409,
            )
        if kind == AssistantRun.Kind.CALL and not self.calls:
            raise ApiError("Распознавание звонков не настроено на сервере CRM.", 503)


def availability(company_id) -> Availability:
    return Availability(configured_kit(), settings_for(company_id))


@transaction.atomic
def update_settings(actor, company_id, data):
    get_membership(actor, company_id, Perm.MANAGE_AI, lock=True)
    current, _ = AssistantSettings.objects.select_for_update().get_or_create(
        organization_id=company_id
    )
    if data.get("version") != current.version:
        raise ApiError("Настройки изменились. Обновите страницу.", 409)
    for flag in ("enabled", "allow_external"):
        if flag in data:
            if not isinstance(data[flag], bool):
                raise ApiError("Некорректное значение настройки.")
            setattr(current, flag, data[flag])
    current.version += 1
    current.save()
    audit.record(company_id, actor, "assistant.updated")
    return current


def _enqueue(actor, company_id, lead_id, kind, **fields):
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id, lock=True)
    availability(company_id).require(kind)
    # Пока предыдущий разбор этого вида не завершён, новый не ставится:
    # повторное нажатие возвращает тот же разбор, а новую запись звонка
    # просим прислать позже, чтобы не потерять её молча.
    pending = lead.assistant_runs.filter(kind=kind, status__in=ACTIVE).first()
    if pending and kind == AssistantRun.Kind.CALL:
        raise ApiError("Предыдущая запись ещё разбирается. Дождитесь результата.", 409)
    if pending:
        return pending
    return AssistantRun.objects.create(
        organization_id=company_id,
        lead=lead,
        requested_by=actor,
        kind=kind,
        **fields,
    )


@transaction.atomic
def request_analysis(actor, company_id, lead_id):
    return _enqueue(actor, company_id, lead_id, AssistantRun.Kind.ANALYSIS)


def _audio(upload):
    if upload is None:
        raise ApiError("Прикрепите запись звонка.")
    name = (upload.name or "call").rsplit("/", 1)[-1][:200]
    if not name.lower().endswith(AUDIO_TYPES):
        raise ApiError("Поддерживаются записи mp3, m4a, wav, ogg, opus и webm.")
    if upload.size > MAX_AUDIO_BYTES:
        raise ApiError("Запись больше 20 МБ. Сократите или сожмите её.", 413)
    return name, encrypt(base64.b64encode(upload.read()).decode())


@transaction.atomic
def request_call_analysis(actor, company_id, lead_id, upload):
    name, audio = _audio(upload)
    return _enqueue(
        actor,
        company_id,
        lead_id,
        AssistantRun.Kind.CALL,
        audio=audio,
        audio_name=name,
    )


def lead_runs(actor, company_id, lead_id, limit=5):
    member = get_membership(actor, company_id)
    lead = find_lead(member, lead_id)
    return list(lead.assistant_runs.order_by("-created_at")[:limit])
