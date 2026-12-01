"""Исполнитель запросов к ИИ-помощнику.

Запрос к модели идёт вне транзакции (он может длиться минуты), результат
записывается под действующей арендой. Перед запуском заново проверяется,
что компания не выключила помощника и не отозвала согласие. Аудио стирается
после завершения, в журнал попадает только код ошибки.
"""

import base64
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crm.core import outbox
from crm.core.crypto import decrypt
from crm.core.errors import ApiError
from crm.sales.models import LeadActivity

from .factory import ProviderKit
from .models import AssistantRun
from .providers import ProviderError
from .services import Availability, configured_kit, settings_for
from .tasks import TASKS, Outcome

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
LEASE_SECONDS = 900
Status = AssistantRun.Status


def _close(job, status, error=""):
    job.status = status
    job.last_error = error
    job.audio = ""  # запись звонка не храним после обработки
    job.finished_at = timezone.now()
    outbox.release(job)
    job.save()


@transaction.atomic
def claim_next():
    now = timezone.now()
    while True:
        job = outbox.lock_next(AssistantRun.objects, now)
        if job is None:
            return None
        if job.attempts < MAX_ATTEMPTS:
            break
        _close(job, Status.FAILED, "attempts_exhausted")
    outbox.take_lease(job, LEASE_SECONDS, now)
    job.attempts += 1
    job.save()
    return job


@transaction.atomic
def _fail(job, error, retryable):
    current = outbox.current_lease(AssistantRun.objects, job)
    if current is None:
        return
    if not retryable or current.attempts >= MAX_ATTEMPTS:
        _close(current, Status.FAILED, error)
        return
    current.status = Status.RETRY
    current.last_error = error
    outbox.release(current)
    delay = outbox.backoff_seconds(current.attempts)
    current.next_attempt_at = timezone.now() + timedelta(seconds=delay)
    current.save()


@transaction.atomic
def _complete(job, outcome: Outcome, kit: ProviderKit):
    current = outbox.current_lease(AssistantRun.objects, job)
    if current is None:
        return
    current.result = outcome.result
    current.provider = kit.name
    current.model = outcome.model
    _close(current, Status.DONE)
    if outcome.transcript:
        LeadActivity.objects.create(
            lead_id=current.lead_id,
            actor_id=current.requested_by_id,
            kind="transcript",
            text=f"Расшифровка звонка:\n{outcome.transcript}",
        )
    if outcome.result.get("summary"):
        LeadActivity.objects.create(
            lead_id=current.lead_id,
            actor_id=current.requested_by_id,
            kind="assistant",
            text=f"ИИ-разбор (проверьте перед действиями): {outcome.result['summary']}",
        )


def process_one(kit: ProviderKit | None = None) -> bool:
    job = claim_next()
    if job is None:
        return False
    available = Availability(kit or configured_kit(), settings_for(job.organization_id))
    try:
        available.require(job.kind)
        audio = base64.b64decode(decrypt(job.audio)) if job.audio else b""
        outcome = TASKS[job.kind].run(job, available.kit, audio)
    except ApiError:
        _fail(job, "unavailable", retryable=False)
    except ProviderError as exc:
        _fail(job, exc.code, exc.retryable)
    except Exception as exc:  # сбой провайдера не должен останавливать исполнитель
        error = type(exc).__name__[:120]
        logger.warning("Разбор ИИ %s не выполнен: %s", job.pk, error)
        _fail(job, error, retryable=True)
    else:
        _complete(job, outcome, available.kit)
    return True


def process_all(kit: ProviderKit | None = None, limit=100) -> int:
    count = 0
    while count < limit and process_one(kit):
        count += 1
    return count
