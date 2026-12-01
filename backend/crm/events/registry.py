"""Реестр подписчиков (Observer).

Подписчик — функция, принимающая `DomainEvent`. Имя подписчика хранится в
очереди доставки, поэтому оно постоянное: переименование оставит старые
доставки без исполнителя.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

from .types import EventType

Handler = Callable[..., None]


@dataclass(frozen=True)
class Subscription:
    name: str
    types: frozenset[EventType]
    handler: Handler


class Registry:
    def __init__(self):
        self._subscriptions: dict[str, Subscription] = {}

    def register(self, name: str, types: Iterable[EventType], handler: Handler):
        existing = self._subscriptions.get(name)
        if existing and existing.handler is not handler:
            raise ImproperlyConfigured(f"Подписчик {name} уже зарегистрирован.")
        types = frozenset(EventType(t) for t in types)
        if not types:
            raise ImproperlyConfigured(f"Подписчик {name}: не указаны события.")
        self._subscriptions[name] = Subscription(name, types, handler)

    def unregister(self, name: str):
        self._subscriptions.pop(name, None)

    def get(self, name: str) -> Subscription | None:
        return self._subscriptions.get(name)

    def names_for(self, event_type: EventType) -> list[str]:
        return sorted(
            s.name for s in self._subscriptions.values() if event_type in s.types
        )


registry = Registry()


def subscriber(name: str, *types: EventType):
    """Декоратор: `@subscriber("notifications.lead_assigned", EventType.X)`."""

    def decorate(handler: Handler) -> Handler:
        registry.register(name, types, handler)
        return handler

    return decorate
