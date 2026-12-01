"""Публикация событий (Facade).

Скрывает от сервисов запись события и раздачу доставок подписчикам. Вызов
допустим только внутри транзакции бизнес-операции: при откате события нет,
после фиксации каждый подписчик получит его хотя бы один раз.
"""

from collections.abc import Iterable, Mapping
from uuid import UUID

from django.db import transaction

from .models import DomainEvent, EventDelivery
from .registry import registry
from .types import EventType


def _plain(data: Mapping | None) -> dict:
    """Значения для JSONField: UUID — строкой, остальное без изменений."""
    return {
        key: str(value) if isinstance(value, UUID) else value
        for key, value in (data or {}).items()
    }


def publish_many(
    event_type: EventType,
    *,
    organization_id,
    subject_ids: Iterable,
    actor=None,
    data: Mapping | None = None,
) -> list[DomainEvent]:
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Событие публикуется только внутри транзакции изменения.")
    payload = _plain(data)
    events = DomainEvent.objects.bulk_create(
        DomainEvent(
            organization_id=organization_id,
            type=EventType(event_type),
            subject_id=subject_id,
            actor=actor,
            data=payload,
        )
        for subject_id in subject_ids
    )
    names = registry.names_for(event_type)
    EventDelivery.objects.bulk_create(
        EventDelivery(event=event, subscriber=name)
        for event in events
        for name in names
    )
    return events


def publish(
    event_type: EventType,
    *,
    organization_id,
    subject_id,
    actor=None,
    data: Mapping | None = None,
) -> DomainEvent:
    (event,) = publish_many(
        event_type,
        organization_id=organization_id,
        subject_ids=[subject_id],
        actor=actor,
        data=data,
    )
    return event
