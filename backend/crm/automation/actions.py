"""Действия сценариев (Command).

Рецепт только описывает действие; выполняет его движок в транзакции запуска.
Каждое действие возвращает строку для журнала запусков. Текст уведомлений
нейтральный, без данных клиента: подробности сотрудник видит в CRM.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Protocol

from crm.notifications.services import enabled_channels, enqueue
from crm.organizations.models import Membership
from crm.organizations.permissions import Perm, can
from crm.sales.models import Lead
from crm.work.services import create_system_task

SUBJECT = "RehubPro CRM"


class Action(Protocol):
    def apply(self, lead: Lead, note: str, run_id: int) -> str: ...


@dataclass(frozen=True)
class CreateTask:
    kind: str
    title: str
    due_at: datetime

    def apply(self, lead, note, run_id):
        task = create_system_task(
            lead, {"kind": self.kind, "title": self.title, "due_at": self.due_at}, note
        )
        return f"Поставлена задача «{task.title}»"


class Audience(Enum):
    """Кому уведомление: ответственному или сотрудникам с правом."""

    ASSIGNEE = None
    LEADERS = Perm.VIEW_ALL_LEADS
    ADMISSIONS = Perm.SEND_ADMISSIONS

    def members(self, lead):
        if self is Audience.ASSIGNEE:
            assignee = lead.assignee
            return [assignee] if assignee.is_active else []
        members = Membership.objects.filter(
            organization_id=lead.organization_id, is_active=True
        ).select_related("user")
        return [m for m in members if can(m, self.value)]


@dataclass(frozen=True)
class Notify:
    audience: Audience
    text: str

    def apply(self, lead, note, run_id):
        sent = 0
        for member in self.audience.members(lead):
            for channel in enabled_channels(member.user):
                enqueue(
                    channel=channel,
                    kind="scenario",
                    dedup_key=f"scenario:{run_id}:{member.user_id}:{channel}",
                    subject=SUBJECT,
                    body=f"{self.text} Откройте CRM, чтобы посмотреть подробности.",
                    url=f"/c/{lead.organization_id}/leads/{lead.id}",
                    user=member.user,
                )
                sent += 1
        return f"Отправлено уведомлений: {sent}"
