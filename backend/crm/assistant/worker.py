"""Исполнитель запросов к ИИ-помощнику.

Запрос к модели идёт вне транзакции (он может длиться минуты), результат
записывается под действующей арендой. Перед запуском заново проверяется,
что компания не выключила помощника и не отозвала согласие. Аудио стирается
после завершения, в журнал попадает только код ошибки.
"""

import base64
import logging

from django.db import transaction
from django.utils import timezone

from crm.core.crypto import decrypt
from crm.core.errors import ApiError
from crm.core.outbox import Queue
from crm.sales.models import LeadActivity

from .factory import ProviderKit
from .models import AssistantRun
from .providers import ProviderError
from .services import Availability, configured_kit, settings_for
from .tasks import TASKS, Outcome

logger = logging.getLogger(__name__)

Status = AssistantRun.Status


class AssistantQueue(Queue):
    model = AssistantRun
    max_attempts = 3
    lease_seconds = 900

    def on_close(self, job, status):
        job.audio = ""  # запись звонка не храним после обработки
        job.finished_at = timezone.now()


queue = AssistantQueue()


@transaction.atomic
def _complete(job, outcome: Outcome, kit: ProviderKit):
    current = queue.current(job)
    if current is None:
        return
    current.result = outcome.result
    current.provider = kit.name
    current.model = outcome.model
    queue.close(current, Status.DONE)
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
    job = queue.claim()
    if job is None:
        return False
    available = Availability(kit or configured_kit(), settings_for(job.organization_id))
    try:
        available.require(job.kind)
        audio = base64.b64decode(decrypt(job.audio)) if job.audio else b""
        outcome = TASKS[job.kind].run(job, available.kit, audio)
    except ApiError:
        queue.fail(job, "unavailable", retryable=False)
    except ProviderError as exc:
        queue.fail(job, exc.code, exc.retryable)
    except Exception as exc:  # сбой провайдера не должен останавливать исполнитель
        error = type(exc).__name__[:120]
        logger.warning("Разбор ИИ %s не выполнен: %s", job.pk, error)
        queue.fail(job, error, retryable=True)
    else:
        _complete(job, outcome, available.kit)
    return True


def process_all(kit: ProviderKit | None = None, limit=100) -> int:
    count = 0
    while count < limit and process_one(kit):
        count += 1
    return count
