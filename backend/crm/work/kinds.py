"""Виды задач рехаба.

Политика вида задаёт название по умолчанию (менеджеру не нужно его писать)
и обязательные поля: выезду без адреса нельзя назначить бригаду.
"""

from dataclasses import dataclass

from crm.core.errors import ApiError

from .models import FollowUpTask

Kind = FollowUpTask.Kind


@dataclass(frozen=True)
class KindPolicy:
    kind: Kind
    default_title: str
    needs_location: bool = False

    def title(self, value: str) -> str:
        return value or self.default_title

    def validate(self, task: FollowUpTask):
        if not task.title:
            raise ApiError("Заполните поле «Что нужно сделать».")
        if self.needs_location and not task.location:
            raise ApiError("Для выезда укажите адрес.")


POLICIES = {
    policy.kind: policy
    for policy in (
        KindPolicy(Kind.CALL, "Позвонить"),
        KindPolicy(Kind.CONSULTATION, "Консультация родственников"),
        KindPolicy(Kind.MOTIVATION, "Мотивационная встреча"),
        KindPolicy(Kind.VISIT, "Выезд за пациентом", needs_location=True),
        KindPolicy(Kind.OTHER, ""),
    )
}


def policy_for(value) -> KindPolicy:
    try:
        return POLICIES[Kind(value)]
    except ValueError:
        raise ApiError("Выберите вид задачи из списка.")
