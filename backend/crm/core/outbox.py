"""Общие механизмы очередей в БД (Transactional Outbox).

Запись очереди хранит status, next_attempt_at, lease_id и lease_until.
Исполнитель берёт запись с SKIP LOCKED и арендой; результат записывается
только при совпадении lease_id (fencing token), поэтому опоздавший
исполнитель не перезапишет результат нового.
"""

import random
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

WAITING = ("pending", "retry")


def eligible(now):
    return Q(status__in=WAITING, next_attempt_at__lte=now) | Q(
        status="sending", lease_until__lte=now
    )


_rotation = ContextVar("worker_rotation", default=None)


@contextmanager
def rotate_companies(paths):
    """Позиция хранится отдельно в каждом исполнителе, без общей блокировки БД."""
    token = _rotation.set((paths, {}))
    try:
        yield
    finally:
        _rotation.reset(token)


def lock_next(queryset, now=None):
    """Следующая готовая запись под блокировкой строки; вызывать в транзакции."""
    now = now or timezone.now()
    rows = queryset.select_for_update(skip_locked=True, of=("self",)).filter(
        eligible(now)
    )
    rotation = _rotation.get()
    model = queryset.model
    if not rotation or model not in rotation[0]:
        return rows.order_by("next_attempt_at", "pk").first()
    from django.db.models import F

    paths, cursors = rotation
    field = paths[model]
    rows = rows.annotate(queue_company=F(field)).order_by(
        "queue_company", "next_attempt_at", "pk"
    )
    job = None
    if model in cursors:
        job = rows.filter(queue_company__gt=cursors[model]).first()
    if not job:
        job = rows.first()
    if job and job.queue_company:
        cursors[model] = job.queue_company
    else:
        cursors.pop(model, None)
    return job


def take_lease(job, seconds, now=None):
    job.status = "sending"
    job.lease_id = uuid.uuid4()
    job.lease_until = (now or timezone.now()) + timedelta(seconds=seconds)


def release(job):
    job.lease_id = None
    job.lease_until = None


def current_lease(queryset, job):
    """Запись под блокировкой, если аренда исполнителя ещё действует."""
    return (
        queryset.select_for_update()
        .filter(pk=job.pk, status="sending", lease_id=job.lease_id)
        .first()
    )


def backoff_seconds(attempt, retry_after=0, cap=3600):
    """Экспоненциальная пауза со случайной добавкой и учётом Retry-After."""
    return max(
        retry_after, min(cap, 30 * 2 ** max(attempt - 1, 0)) + random.randint(0, 15)
    )


class Queue:
    """Очередь записей одной модели (Template Method).

    Общий цикл исполнителя: `claim` берёт готовую запись под арендой, работа
    выполняется вне транзакции, итог записывается под той же арендой
    (`finish`, `fail`). Подкласс задаёт модель и лимиты, а в хуке `on_close`
    — что сделать с записью при завершении: стереть содержимое, отметить
    время. Записи хранят status, attempts, last_error и поля аренды.
    """

    model = None
    max_attempts = 8
    lease_seconds = 300
    failed = "failed"
    retry = "retry"

    def on_close(self, job, status):
        """Хук завершения; запись сохраняется сразу после него."""

    @property
    def objects(self):
        return self.model.objects

    @transaction.atomic
    def claim(self):
        now = timezone.now()
        while True:
            job = lock_next(self.objects, now)
            if job is None:
                return None
            if job.attempts < self.max_attempts:
                break
            self.close(job, self.failed, "attempts_exhausted")
        take_lease(job, self.lease_seconds, now)
        job.attempts += 1
        job.save()
        return job

    def current(self, job):
        """Запись под блокировкой, если аренда ещё наша; вызывать в транзакции."""
        return current_lease(self.objects, job)

    def close(self, job, status, error=""):
        job.status = status
        job.last_error = error
        release(job)
        self.on_close(job, status)
        job.save()

    def postpone(self, job, error, retry_after=0):
        """Повтор с паузой; при исчерпанных попытках — окончательный отказ."""
        if job.attempts >= self.max_attempts:
            self.close(job, self.failed, error)
            return
        job.status = self.retry
        job.last_error = error
        release(job)
        delay = backoff_seconds(job.attempts, retry_after)
        job.next_attempt_at = timezone.now() + timedelta(seconds=delay)
        job.save()

    @transaction.atomic
    def finish(self, job, status, error=""):
        current = self.current(job)
        if current is not None:
            self.close(current, status, error)
        return current

    @transaction.atomic
    def fail(self, job, error, retryable, retry_after=0):
        current = self.current(job)
        if current is None:
            return None
        if retryable:
            self.postpone(current, error, retry_after)
        else:
            self.close(current, self.failed, error)
        return current
