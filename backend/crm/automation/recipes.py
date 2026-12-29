"""Рецепты сценариев рехаба (Strategy).

Рецепт описывает параметры и решает по событию или по расписанию, что нужно
сделать с обращением, возвращая план (`Plan`). Побочных эффектов рецепт не
имеет: план выполняет движок. Новый рецепт добавляется классом в RECIPES.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Exists, Max, OuterRef
from django.utils import timezone

from crm.core.errors import ApiError
from crm.events.types import EventType
from crm.sales.models import Lead, PipelineStage
from crm.work.models import FollowUpTask

from .actions import Action, Audience, CreateTask, Notify
from .params import DAY, Param, duration_label

Kind = PipelineStage.Kind
# Периодические проверки не поднимают старые обращения при включении сценария.
LOOKBACK = timedelta(days=7)


@dataclass(frozen=True)
class Plan:
    lead: Lead
    key: str
    actions: tuple[Action, ...]


class Recipe:
    code = ""
    title = ""
    description = ""
    params: tuple[Param, ...] = ()
    events: frozenset = frozenset()
    periodic = False
    # Можно добавить несколько раз с разными параметрами.
    repeatable = False

    def clean_params(self, company_id, raw) -> dict:
        raw = raw if isinstance(raw, dict) else {}
        return {
            p.name: p.clean(company_id, raw.get(p.name, p.default)) for p in self.params
        }

    def on_event(self, scenario, event, lead) -> Plan | None:
        return None

    def scan(self, scenario, now) -> Iterable[Plan]:
        return ()


def _open_leads(scenario):
    return (
        Lead.objects.filter(
            organization_id=scenario.organization_id,
            stage__kind=Kind.OPEN,
            assignee__is_active=True,
        )
        .exclude(deferred_until__gt=timezone.now())
        .select_related("assignee__user")
    )


class NewLeadCall(Recipe):
    code = "new_lead_call"
    title = "Позвонить по новой заявке"
    description = "Каждой новой заявке ставится задача «Позвонить» ответственному."
    params = (
        Param("delay", "Срок звонка", "duration", 15),
        Param("title", "Название задачи", "text", "Позвонить по новой заявке"),
    )
    events = frozenset({EventType.LEAD_CREATED})

    def on_event(self, scenario, event, lead):
        if (
            lead.contact_target == "none"
            or event.data.get("stage_kind") != Kind.OPEN
            or lead.stage.kind != Kind.OPEN
            or lead.stage_changes.filter(at__gt=event.occurred_at)
            .exclude(to_stage__kind=Kind.OPEN)
            .exists()
        ):
            return None
        due_at = event.occurred_at + timedelta(minutes=scenario.params["delay"])
        task = CreateTask("call", scenario.params["title"], due_at, Kind.OPEN)
        return Plan(lead, "created", (task,))


class StageTask(Recipe):
    code = "stage_task"
    title = "Задача при переходе на этап"
    description = "Когда обращение попадает на выбранный этап, ставится задача."
    params = (
        Param("stage", "Этап", "stage"),
        Param("kind", "Вид задачи", "task_kind", "call"),
        Param("title", "Название задачи", "text", ""),
        Param("delay", "Срок", "duration", DAY),
    )
    events = frozenset({EventType.LEAD_STAGE_CHANGED})
    repeatable = True

    def clean_params(self, company_id, raw):
        params = super().clean_params(company_id, raw)
        if params["kind"] == FollowUpTask.Kind.OTHER and not params["title"]:
            raise ApiError("Для задачи вида «Другое» укажите название.")
        return params

    def on_event(self, scenario, event, lead):
        # Перенос при архивировании этапа — настройка воронки, не шаг работы.
        if (
            event.data.get("reason")
            or event.data.get("stage_id") != scenario.params["stage"]
        ):
            return None
        params = scenario.params
        if params["kind"] == "call" and lead.contact_target == "none":
            return None
        due_at = event.occurred_at + timedelta(minutes=params["delay"])
        scope = ""
        if params["kind"] == "call" and event.data.get("stage_kind") == Kind.REFUSED:
            # К моменту обработки отказ мог быть снят, даже если позже отказали снова.
            if (
                lead.stage.kind != Kind.REFUSED
                or lead.stage_changes.filter(at__gt=event.occurred_at)
                .exclude(to_stage__kind=Kind.REFUSED)
                .exists()
            ):
                return None
            scope = Kind.REFUSED
        task = CreateTask(params["kind"], params["title"], due_at, scope)
        return Plan(lead, f"event:{event.id}", (task,))


class AdmissionHandoff(Recipe):
    code = "admission_handoff"
    title = "Поступил — подтвердить передачу в RehubPro"
    description = (
        "Когда клиент переходит на этап «Поступил», руководители получают "
        "напоминание подтвердить передачу в RehubPro."
    )
    events = frozenset({EventType.LEAD_STAGE_CHANGED})

    def on_event(self, scenario, event, lead):
        if event.data.get("reason") or event.data.get("stage_kind") != Kind.ADMITTED:
            return None
        notify = Notify(
            Audience.ADMISSIONS, "Клиент поступил — подтвердите передачу в RehubPro."
        )
        return Plan(lead, f"event:{event.id}", (notify,))


class ResponseSla(Recipe):
    code = "response_sla"
    title = "Заявка без ответа"
    description = (
        "Если по новой заявке никто не позвонил и не сменил этап, руководители и "
        "ответственный получают уведомление."
    )
    params = (Param("delay", "Ждать ответа не дольше", "duration", 30),)
    periodic = True

    def scan(self, scenario, now):
        limit = now - timedelta(minutes=scenario.params["delay"])
        leads = _open_leads(scenario).filter(
            first_response_at__isnull=True,
            created_at__lte=limit,
            created_at__gt=limit - LOOKBACK,
        )
        text = (
            "Заявка ждёт первого ответа дольше "
            f"{duration_label(scenario.params['delay'])}."
        )
        for lead in leads:
            yield Plan(
                lead,
                "no_response",
                (Notify(Audience.ASSIGNEE, text), Notify(Audience.LEADERS, text)),
            )


class ForgottenLead(Recipe):
    code = "forgotten_lead"
    title = "Забытое обращение"
    description = (
        "Если по открытому обращению давно не было действий и не запланирован "
        "ни контакт, ни задача, ответственный получает напоминание."
    )
    params = (Param("delay", "Без действий дольше", "duration", 2 * DAY),)
    periodic = True

    def scan(self, scenario, now):
        limit = now - timedelta(minutes=scenario.params["delay"])
        planned = FollowUpTask.objects.sales().filter(
            lead=OuterRef("pk"),
            cancelled_at__isnull=True,
            completed_at__isnull=True,
            due_at__gt=now,
        )
        leads = (
            _open_leads(scenario)
            .exclude(next_contact_at__gt=now)
            .annotate(last_at=Max("activities__created_at"), planned=Exists(planned))
            .filter(planned=False, last_at__lte=limit, last_at__gt=limit - LOOKBACK)
        )
        text = (
            "По обращению нет действий дольше "
            f"{duration_label(scenario.params['delay'])}."
        )
        for lead in leads:
            # Новый ключ на каждый период тишины: новое действие сбрасывает его.
            yield Plan(
                lead,
                f"idle:{lead.last_at.isoformat()}",
                (Notify(Audience.ASSIGNEE, text),),
            )


RECIPES: dict[str, Recipe] = {
    recipe.code: recipe
    for recipe in (
        NewLeadCall(),
        ResponseSla(),
        StageTask(),
        AdmissionHandoff(),
        ForgottenLead(),
    )
}


def recipe_for(code) -> Recipe:
    recipe = RECIPES.get(code) if isinstance(code, str) else None
    if recipe is None:
        raise ApiError("Неизвестный сценарий.")
    return recipe
