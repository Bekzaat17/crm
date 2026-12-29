"""Отчёт центра за период (Composite): собирает секции из `sections`.

Область данных задаёт стратегия роли (`leads_for`): менеджер видит только
свои обращения, руководитель и администратор — все.
"""

from django.conf import settings

from .context import ReportContext
from .period import Period
from .sections import SECTIONS


class Report:
    def __init__(self, member, period: Period, query, sections=SECTIONS):
        self.context = ReportContext(member, period, query)
        self.sections = sections

    def data(self):
        ctx = self.context
        return {
            "period": {
                "from": ctx.period.first.isoformat(),
                "to": ctx.period.last.isoformat(),
                "bucket": ctx.period.bucket,
            },
            "scope": "company" if ctx.see_all else "own",
            **{
                section.key: section.build(ctx)
                for section in self.sections
                if settings.LEGACY_AFTERCARE or section.key != "aftercare"
            },
        }
