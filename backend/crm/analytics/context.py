"""Общие данные отчёта за период.

Секции отчёта читают одни и те же выборки; контекст считает каждую один раз
и по требованию (cached_property). Все выборки ограничены областью доступа
сотрудника (`leads_for`) и необязательным фильтром по ответственному.

Два вида цифр:
- события периода — обращение создано, клиент поступил или отказался в
  период (`created`, `admitted`, `refused`);
- когорта — обращения, созданные в период, и как далеко они дошли
  (`reached`), независимо от того, когда это случилось.
"""

from functools import cached_property

from django.db.models import F

from crm.core.validation import identifier
from crm.organizations.models import Membership
from crm.organizations.permissions import Perm, can
from crm.sales.models import LeadStageChange, PipelineStage
from crm.sales.selectors import leads_for

from .period import Period

Kind = PipelineStage.Kind


class ReportContext:
    def __init__(self, member, period: Period, query):
        self.member = member
        self.period = period
        self.see_all = can(member, Perm.VIEW_ALL_LEADS)
        leads = leads_for(member)
        if query.get("assignee") and self.see_all:
            leads = leads.filter(assignee_id=identifier(query["assignee"]))
        self.leads = leads

    @property
    def company_id(self):
        return self.member.organization_id

    @cached_property
    def cohort(self):
        """Выборка обращений, созданных в период (для подзапросов)."""
        return self.leads.filter(
            created_at__gte=self.period.start, created_at__lt=self.period.end
        )

    @cached_property
    def created(self) -> list[dict]:
        """Обращения, созданные в период."""
        return list(
            self.cohort.values(
                "id",
                "created_at",
                "first_response_at",
                "source",
                "assignee_id",
                "addiction",
            )
        )

    @cached_property
    def created_ids(self) -> set:
        return {lead["id"] for lead in self.created}

    def _outcomes(self, kind):
        """Первый за период переход обращения в этап типа kind."""
        first = {}
        changes = (
            LeadStageChange.objects.filter(
                lead__in=self.leads,
                at__gte=self.period.start,
                at__lt=self.period.end,
                to_stage__kind=kind,
            )
            .exclude(from_stage__kind=kind)
            .order_by("at", "id")
            .values(
                "lead_id",
                "at",
                created_at=F("lead__created_at"),
                source=F("lead__source"),
                assignee_id=F("lead__assignee_id"),
                reason=F("lead__refusal_reason"),
            )
        )
        for change in changes:
            first.setdefault(change["lead_id"], change)
        return list(first.values())

    @cached_property
    def admitted(self) -> list[dict]:
        return self._outcomes(Kind.ADMITTED)

    @cached_property
    def refused(self) -> list[dict]:
        return self._outcomes(Kind.REFUSED)

    @cached_property
    def reached(self) -> dict:
        """Этапы, в которые входили обращения когорты: {lead_id: {stage_id}}."""
        reached = {lead_id: set() for lead_id in self.created_ids}
        for lead_id, stage_id in LeadStageChange.objects.filter(
            lead__in=self.cohort.values("id")
        ).values_list("lead_id", "to_stage_id"):
            reached[lead_id].add(stage_id)
        return reached

    @cached_property
    def members(self) -> list[Membership]:
        """Сотрудники компании, включая отключённых (их цифры за период)."""
        return list(
            Membership.objects.select_related("user").filter(
                organization_id=self.company_id
            )
        )

    @cached_property
    def stages(self) -> list[PipelineStage]:
        return list(
            PipelineStage.objects.filter(
                organization_id=self.company_id, is_active=True
            ).order_by("position", "name")
        )

    @cached_property
    def cohort_admitted(self) -> set:
        """Обращения когорты, дошедшие до поступления (когда угодно)."""
        admitted_stages = set(
            PipelineStage.objects.filter(
                organization_id=self.company_id, kind=Kind.ADMITTED
            ).values_list("pk", flat=True)
        )
        return {
            lead_id
            for lead_id, stages in self.reached.items()
            if stages & admitted_stages
        }
