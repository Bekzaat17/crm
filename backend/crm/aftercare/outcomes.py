"""Что делать по итогу контакта с выпускником (Strategy).

Политика итога задаёт дополнительный контакт и смену статуса
сопровождения; при срыве открывается повторное обращение.
"""

from dataclasses import dataclass

from crm.core.errors import ApiError

from .models import AftercareCase, AftercareCheckin

Outcome = AftercareCheckin.Outcome


@dataclass(frozen=True)
class OutcomePolicy:
    outcome: Outcome
    # (через сколько дней, подпись) дополнительного контакта
    followup: tuple[int, str] | None = None
    case_status: str | None = None
    readmit: bool = False


POLICIES = {
    policy.outcome: policy
    for policy in (
        OutcomePolicy(Outcome.STABLE),
        OutcomePolicy(Outcome.STRUGGLING, followup=(7, "Дополнительный звонок")),
        OutcomePolicy(Outcome.NO_CONTACT, followup=(3, "Повторная попытка связаться")),
        OutcomePolicy(
            Outcome.RELAPSE, case_status=AftercareCase.Status.RELAPSE, readmit=True
        ),
    )
}


def policy_for(value) -> OutcomePolicy:
    try:
        return POLICIES[Outcome(value)]
    except ValueError:
        raise ApiError("Выберите итог контакта.")
