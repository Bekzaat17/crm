"""Параметры рецептов: тип, подпись, значение по умолчанию и проверка.

Длительность выбирается из понятных вариантов («30 минут», «2 дня»), а не
вводится числом: так меньше ошибок и не нужен выбор единиц измерения.
"""

from dataclasses import dataclass

from crm.core.errors import ApiError
from crm.core.validation import identifier
from crm.sales.models import PipelineStage
from crm.work.models import FollowUpTask

MINUTE, HOUR, DAY = 1, 60, 1440
DURATIONS = (
    (15, "15 минут"),
    (30, "30 минут"),
    (HOUR, "1 час"),
    (2 * HOUR, "2 часа"),
    (4 * HOUR, "4 часа"),
    (DAY, "1 день"),
    (2 * DAY, "2 дня"),
    (3 * DAY, "3 дня"),
    (7 * DAY, "1 неделя"),
    (14 * DAY, "2 недели"),
    (30 * DAY, "1 месяц"),
)


def duration_label(minutes):
    return dict(DURATIONS).get(minutes, f"{minutes} мин")


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    kind: str  # duration | stage | task_kind | text
    default: object = None

    def clean(self, company_id, value):
        if self.kind == "duration":
            if value not in dict(DURATIONS):
                raise ApiError(f"Выберите значение «{self.label}» из списка.")
            return value
        if self.kind == "task_kind":
            if value not in FollowUpTask.Kind.values:
                raise ApiError("Выберите вид задачи из списка.")
            return value
        if self.kind == "stage":
            stage = PipelineStage.objects.filter(
                organization_id=company_id, pk=identifier(value), is_active=True
            ).first()
            if stage is None:
                raise ApiError("Выберите действующий этап воронки.")
            return str(stage.pk)
        if not isinstance(value, str) or len(value.strip()) > 240:
            raise ApiError(f"Поле «{self.label}»: не более 240 символов.")
        return value.strip()

    def describe(self):
        data = {"name": self.name, "label": self.label, "kind": self.kind}
        if self.kind == "duration":
            data["choices"] = [{"value": v, "label": label} for v, label in DURATIONS]
        if self.kind == "task_kind":
            data["choices"] = [
                {"value": v, "label": label} for v, label in FollowUpTask.Kind.choices
            ]
        return data
