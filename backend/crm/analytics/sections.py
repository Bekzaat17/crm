"""Секции отчёта (Strategy): каждая считает свою часть из общего контекста.

Секция — объект с ключом ответа и методом `build(ctx)`. Отчёт собирает их
по списку `SECTIONS` (Composite), поэтому новая метрика добавляется классом,
без правок остальных. Каждая секция делает фиксированное число запросов:
их количество не растёт вместе с числом обращений.
"""

from collections import Counter, defaultdict
from statistics import median

from django.db.models import Count
from django.utils import timezone

from crm.aftercare.models import AftercareCase, AftercareCheckin
from crm.intake.models import LeadAttribution
from crm.sales.models import Addiction, PipelineStage
from crm.work.models import FollowUpTask

from .context import ReportContext

Kind = PipelineStage.Kind
NO_SOURCE = "Не указан"
NO_REASON = "Без причины"
NO_CAMPAIGN = "Без UTM-меток"
OTHER = "Другие"
TOP = 8
# Цель по скорости реакции: родственник в остром состоянии не ждёт дольше.
RESPONSE_TARGET_MINUTES = 15


def rate(part, whole):
    return round(part / whole, 4) if whole else None


def top(counter):
    ordered = counter.most_common()
    head, tail = ordered[:TOP], ordered[TOP:]
    if tail:
        head.append((OTHER, sum(count for _, count in tail)))
    return head


def clean(text, empty):
    return " ".join(text.split()) or empty


def response_minutes(leads):
    return [
        (lead["first_response_at"] - lead["created_at"]).total_seconds() / 60
        for lead in leads
        if lead["first_response_at"]
    ]


def median_or_none(values, digits=0):
    return round(median(values), digits or None) if values else None


class Section:
    key = ""

    def build(self, ctx: ReportContext):
        raise NotImplementedError


class Totals(Section):
    key = "totals"

    def build(self, ctx):
        created, admitted = len(ctx.created), len(ctx.admitted)
        return {
            "created": created,
            "admitted": admitted,
            "refused": len(ctx.refused),
            "conversion": rate(len(ctx.cohort_admitted), created),
        }


class Response(Section):
    """Скорость первого ответа по обращениям, созданным за период."""

    key = "response"

    def build(self, ctx):
        minutes = response_minutes(ctx.created)
        fast = sum(1 for value in minutes if value <= RESPONSE_TARGET_MINUTES)
        return {
            "responded": len(minutes),
            "waiting": len(ctx.created) - len(minutes),
            "median_minutes": median_or_none(minutes),
            "within_target": rate(fast, len(minutes)),
            "target_minutes": RESPONSE_TARGET_MINUTES,
        }


class Series(Section):
    key = "series"

    def build(self, ctx):
        buckets = {day: Counter() for day in ctx.period.buckets()}
        for lead in ctx.created:
            buckets[ctx.period.bucket_of(lead["created_at"])]["created"] += 1
        for change in ctx.admitted:
            buckets[ctx.period.bucket_of(change["at"])]["admitted"] += 1
        return [
            {
                "start": day.isoformat(),
                "created": c["created"],
                "admitted": c["admitted"],
            }
            for day, c in buckets.items()
        ]


class Funnel(Section):
    """Путь когорты по этапам: сколько обращений периода дошли до каждого
    этапа или дальше. Отказ — не шаг пути, он в отдельной секции."""

    key = "funnel"

    def build(self, ctx):
        steps = [s for s in ctx.stages if s.kind != Kind.REFUSED]
        order = {stage.pk: index for index, stage in enumerate(steps)}
        furthest = Counter()
        for stage_ids in ctx.reached.values():
            positions = [order[s] for s in stage_ids if s in order]
            if positions:
                furthest[max(positions)] += 1
        total = len(ctx.created)
        rows, remaining = [], total
        for index, stage in enumerate(steps):
            rows.append(
                {
                    "stage": stage.name,
                    "kind": stage.kind,
                    "color": stage.color,
                    "count": remaining,
                    "rate": rate(remaining, total),
                }
            )
            remaining -= furthest[index]
        return rows


class TimeToAdmission(Section):
    """Сколько дней проходит от обращения до поступления."""

    key = "time_to_admission"

    def build(self, ctx):
        days = [
            (change["at"] - change["created_at"]).total_seconds() / 86400
            for change in ctx.admitted
        ]
        return {"median_days": median_or_none(days, 1)}


class Sources(Section):
    """Источники: события периода и конверсия в поступление."""

    key = "sources"

    def build(self, ctx):
        created = Counter(clean(lead["source"], NO_SOURCE) for lead in ctx.created)
        admitted = Counter(clean(c["source"], NO_SOURCE) for c in ctx.admitted)
        refused = Counter(clean(c["source"], NO_SOURCE) for c in ctx.refused)
        converted = Counter(
            clean(lead["source"], NO_SOURCE)
            for lead in ctx.created
            if lead["id"] in ctx.cohort_admitted
        )
        ordered = [name for name, _ in top(created + admitted + refused)]
        named = set(ordered) - {OTHER}

        def grouped(counter):
            """Источники вне первых TOP сливаются в «Другие»."""
            result = Counter()
            for name, count in counter.items():
                result[name if name in named else OTHER] += count
            return result

        created, admitted, refused, converted = map(
            grouped, (created, admitted, refused, converted)
        )
        return [
            {
                "name": name,
                "created": created[name],
                "admitted": admitted[name],
                "refused": refused[name],
                "conversion": rate(converted[name], created[name]),
            }
            for name in ordered
        ]


class Campaigns(Section):
    """Реклама: заявки с сайта по UTM-меткам и сколько из них поступили."""

    key = "campaigns"

    def build(self, ctx):
        attributions = LeadAttribution.objects.filter(
            lead__in=ctx.cohort.values("id")
        ).values_list("lead_id", "utm_source", "utm_campaign")
        created, admitted = Counter(), Counter()
        for lead_id, source, campaign in attributions:
            name = " / ".join(filter(None, [source, campaign])) or NO_CAMPAIGN
            created[name] += 1
            admitted[name] += lead_id in ctx.cohort_admitted
        return [
            {
                "name": name,
                "created": count,
                "admitted": admitted[name],
                "conversion": rate(admitted[name], count),
            }
            for name, count in created.most_common(TOP)
        ]


class Addictions(Section):
    """С какими зависимостями обращаются и кто из них поступает."""

    key = "addictions"

    def build(self, ctx):
        created = Counter(lead["addiction"] for lead in ctx.created)
        admitted = Counter(
            lead["addiction"]
            for lead in ctx.created
            if lead["id"] in ctx.cohort_admitted
        )
        labels = dict(Addiction.choices)
        return [
            {
                "name": labels.get(value, value),
                "created": count,
                "admitted": admitted[value],
                "conversion": rate(admitted[value], count),
            }
            for value, count in created.most_common()
        ]


class RefusalReasons(Section):
    key = "refusal_reasons"

    def build(self, ctx):
        labels, counts = {}, Counter()
        for change in ctx.refused:
            text = clean(change["reason"], NO_REASON)
            labels.setdefault(text.casefold(), text)
            counts[text.casefold()] += 1
        return [
            {"reason": labels.get(key, OTHER), "count": count}
            for key, count in top(counts)
        ]


class Aftercare(Section):
    """Сопровождение: выписки, срывы и рекомендации выпускников."""

    key = "aftercare"

    def build(self, ctx):
        period = ctx.period
        cases = AftercareCase.objects.filter(lead__in=ctx.leads)
        discharged = cases.filter(
            discharged_on__gte=period.first, discharged_on__lte=period.last
        )
        by_status = dict(discharged.values_list("status").annotate(n=Count("id")))
        relapses = AftercareCheckin.objects.filter(
            case__in=cases,
            outcome=AftercareCheckin.Outcome.RELAPSE,
            completed_at__gte=period.start,
            completed_at__lt=period.end,
        ).count()
        readmission_ids = set(
            cases.exclude(readmission=None).values_list("readmission_id", flat=True)
        )
        discharged_count = sum(by_status.values())
        return {
            "active": cases.filter(status=AftercareCase.Status.ACTIVE).count(),
            "discharged": discharged_count,
            "relapses": relapses,
            # Доля срывов среди выписанных в период.
            "relapse_rate": rate(
                by_status.get(AftercareCase.Status.RELAPSE, 0), discharged_count
            ),
            "readmitted": sum(
                1 for change in ctx.admitted if change["lead_id"] in readmission_ids
            ),
            "referrals": ctx.leads.filter(
                referrer__isnull=False,
                created_at__gte=period.start,
                created_at__lt=period.end,
            ).count(),
        }


class Team(Section):
    key = "team"

    def build(self, ctx):
        if not ctx.see_all:
            return None
        created = Counter(lead["assignee_id"] for lead in ctx.created)
        admitted = Counter(c["assignee_id"] for c in ctx.admitted)
        refused = Counter(c["assignee_id"] for c in ctx.refused)
        converted = Counter(
            lead["assignee_id"]
            for lead in ctx.created
            if lead["id"] in ctx.cohort_admitted
        )
        responses = defaultdict(list)
        for lead in ctx.created:
            responses[lead["assignee_id"]].extend(response_minutes([lead]))
        overdue = dict(
            FollowUpTask.objects.sales()
            .filter(
                lead__in=ctx.leads,
                cancelled_at__isnull=True,
                completed_at__isnull=True,
                due_at__lte=timezone.now(),
            )
            .values_list("lead__assignee_id")
            .annotate(n=Count("id"))
        )
        involved = set(created) | set(admitted) | set(refused) | set(overdue)
        rows = [
            {
                "id": str(m.pk),
                "name": m.user.name,
                "created": created[m.pk],
                "admitted": admitted[m.pk],
                "refused": refused[m.pk],
                "conversion": rate(converted[m.pk], created[m.pk]),
                "response_minutes": median_or_none(responses[m.pk]),
                "overdue_tasks": overdue.get(m.pk, 0),
            }
            for m in ctx.members
            if m.is_active or m.pk in involved
        ]
        return sorted(rows, key=lambda r: (-r["admitted"], -r["created"], r["name"]))


class Assignees(Section):
    key = "assignees"

    def build(self, ctx):
        if not ctx.see_all:
            return []
        return sorted(
            (
                {"id": str(m.pk), "name": m.user.name}
                for m in ctx.members
                if m.is_active
            ),
            key=lambda m: m["name"].casefold(),
        )


SECTIONS: tuple[Section, ...] = (
    Assignees(),
    Totals(),
    Response(),
    TimeToAdmission(),
    Series(),
    Funnel(),
    Sources(),
    Campaigns(),
    Addictions(),
    RefusalReasons(),
    Aftercare(),
    Team(),
)
