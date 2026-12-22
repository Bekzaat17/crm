"""Исполнитель запросов к ИИ-помощнику.

Запрос к модели идёт вне транзакции (он может длиться минуты), результат
записывается под действующей арендой. Перед запуском заново проверяется,
что компания не выключила помощника и не отозвала согласие. Аудио стирается
после завершения, в журнал попадает только код ошибки.
"""

import base64
import logging
from datetime import timedelta
from random import uniform

from django.db import transaction
from django.utils import timezone

from crm.core.crypto import decrypt
from crm.core.errors import ApiError
from crm.core.outbox import Queue, release
from crm.organizations.context import get_membership
from crm.sales.models import LeadActivity
from crm.sales.selectors import find_lead

from .billing import Waiting
from .chat import check_chat
from .credits import settle
from .factory import ProviderKit
from .models import AssistantRun
from .providers import ProviderError
from .services import Availability, settings_for
from .tasks import TASKS, Outcome

logger = logging.getLogger(__name__)

Status = AssistantRun.Status


class AssistantQueue(Queue):
    model = AssistantRun
    max_attempts = 3
    lease_seconds = 900

    def on_close(self, job, status):
        job.usage.filter(state="pending").update(state="unknown")
        if job.usage.filter(state__in=["unknown", "excess"]).exists():
            job.last_error = "reconciliation"
        settle(job, status == Status.DONE)
        job.audio = ""  # запись звонка не храним после обработки
        job.audio_name = ""
        job.checkpoint = ""
        job.finished_at = timezone.now()

    @transaction.atomic
    def park(self, job, reason):
        current = self.current(job)
        if not current:
            return
        now = timezone.now()
        if (
            current.created_at + timedelta(minutes=30) <= now
            or current.usage.exclude(stage="speech", state="done").exists()
        ):
            self.close(current, self.failed, "wait_expired")
            return
        # Ожидание ресурса не является попыткой отправки.
        current.attempts -= 1
        current.status = Status.RETRY
        current.last_error = reason
        current.next_attempt_at = now + timedelta(
            seconds=uniform(0.4, 1.4) if reason == "capacity" else uniform(15, 30)
        )
        release(current)
        current.save()


queue = AssistantQueue()


@transaction.atomic
def _complete(job, outcome: Outcome, kit: ProviderKit):
    current = queue.current(job)
    if current is None:
        return
    if current.kind == "background":
        from .automatic import complete

        complete(current, outcome)
    current.result = outcome.result
    current.provider = kit.name
    current.model = outcome.model
    queue.close(current, Status.DONE)
    if outcome.transcript and not current.pricing.get("paid"):
        LeadActivity.objects.create(
            lead_id=current.lead_id,
            actor_id=current.requested_by_id,
            kind="transcript",
            text=f"Расшифровка звонка:\n{outcome.transcript}",
        )
    if current.kind == "background" and outcome.result.get("summary"):
        lines = ["Авторазбор переписки", outcome.result["summary"]]
        if outcome.result.get("next_step"):
            lines.append("Следующий шаг · " + outcome.result["next_step"])
        lines.extend(outcome.result.get("automatic", []))
        if outcome.result.get("sources"):
            lines.append("Материалы центра · " + ", ".join(outcome.result["sources"]))
        LeadActivity.objects.create(
            lead_id=current.lead_id, actor=None, kind="assistant", text="\n".join(lines)
        )
    elif current.lead_id and outcome.result.get("summary"):
        LeadActivity.objects.create(
            lead_id=current.lead_id,
            actor_id=current.requested_by_id,
            kind="assistant",
            text=f"ИИ-разбор (проверьте перед действиями): {outcome.result['summary']}",
        )


def process_one(kit: ProviderKit | None = None) -> bool:
    from .automatic import dispatch

    prepared = dispatch()
    job = queue.claim()
    if job is None:
        return prepared
    if (
        (job.pricing.get("paid") or job.operation or job.kind == "call")
        and job.attempts > 1
        and (
            job.kind == "report"
            or job.usage.exclude(stage="speech", state="done").exists()
            or (job.usage.exists() and not job.checkpoint)
        )
    ):
        job.usage.filter(state="pending").update(state="unknown")
        queue.fail(job, "reconciliation", False)
        return True
    if (
        job.last_error in {"capacity", "reconciliation"}
        and job.created_at + timedelta(minutes=30) <= timezone.now()
    ):
        queue.fail(job, "wait_expired", False)
        return True
    if (
        not job.credits
        or not job.pricing
        or not job.entries.filter(kind="hold", amount=-job.credits).exists()
    ):
        queue.fail(job, "missing_hold", False)
        return True
    from .router import pinned

    try:
        cfg = settings_for(job.organization_id)
        selected = pinned(job, cfg)
        available = Availability(selected, cfg)
        available.require(job.kind)
        from .billing import check_capacity

        check_capacity(selected, job.pricing)
        member = get_membership(job.requested_by, job.organization_id)
        if job.kind == "summary":
            from crm.organizations.permissions import Perm, require

            require(member, Perm.MANAGE_AI)
        else:
            job.lead = find_lead(member, job.lead_id)
        if job.chat_id:
            check_chat(job.chat, job.lead_id, job.kind)
        if job.lead_id:
            from .services import context_stamp

            if (
                context_stamp(job.lead) != job.context_stamp
                or job.lead.version != job.source_version
            ):
                raise ApiError("Черновик устарел.", 409)
        audio = base64.b64decode(decrypt(job.audio)) if job.audio else b""
        outcome = TASKS[job.kind].run(job, kit or available.kit, audio)
    except Waiting as exc:
        queue.park(job, exc.reason)
    except ApiError:
        queue.fail(job, "unavailable", retryable=False)
    except ProviderError as exc:
        queue.fail(
            job,
            exc.code,
            exc.retryable and not job.pricing.get("paid") and job.kind != "call",
        )
    except Exception as exc:  # сбой провайдера не должен останавливать исполнитель
        error = type(exc).__name__[:120]
        logger.warning("Разбор ИИ %s не выполнен: %s", job.pk, error)
        queue.fail(
            job, error, retryable=not job.pricing.get("paid") and job.kind != "call"
        )
    else:
        _complete(job, outcome, kit or available.kit)
    return True


def process_all(kit: ProviderKit | None = None, limit=100) -> int:
    count = 0
    while count < limit and process_one(kit):
        count += 1
    return count
