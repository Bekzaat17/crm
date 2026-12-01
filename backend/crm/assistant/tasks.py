"""Сценарии помощника (Strategy).

Сценарий собирает запрос, вызывает модель набора провайдера и проверяет
ответ: модель только предлагает — поля обращения меняет менеджер, нажав
«Применить» в карточке. Ответ сверяется со справочниками CRM, лишнее
отбрасывается.
"""

from dataclasses import dataclass
from typing import Protocol

from crm.sales.models import Addiction, Lead, Readiness

from .context import lead_dossier
from .factory import ProviderKit
from .models import AssistantRun
from .providers import ProviderError

SYSTEM = """Ты помощник менеджера отдела приёма реабилитационного центра для \
людей с зависимостями. По истории обращения кратко опиши ситуацию и предложи \
следующий шаг менеджера: позвонить, провести консультацию родственников, \
договориться о мотивационной встрече или выезде.
Правила:
- Опирайся только на факты из истории. Если данных нет — оставь поле пустым.
- Не ставь диагнозов и не давай медицинских рекомендаций.
- Пиши по-русски, коротко и по делу, без оценок людей.
- Срочно — только при угрозе жизни, острой интоксикации или абстиненции."""

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "2–4 предложения: кто обратился, что происходит, на чём остановились",
        },
        "next_step": {"type": "string", "description": "Следующее действие менеджера"},
        "addiction": {"type": "string", "enum": Addiction.values},
        "readiness": {"type": "string", "enum": Readiness.values},
        "urgent": {"type": "boolean"},
        "risks": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Что может помешать поступлению; не больше трёх пунктов",
        },
    },
    "required": ["summary", "next_step", "addiction", "readiness", "urgent", "risks"],
    "additionalProperties": False,
}


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) else ""


def clean_analysis(raw: dict) -> dict:
    """Ответ модели в границах справочников CRM."""
    return {
        "summary": _text(raw.get("summary"), 2000),
        "next_step": _text(raw.get("next_step"), 500),
        "addiction": raw.get("addiction")
        if raw.get("addiction") in Addiction.values
        else "",
        "readiness": raw.get("readiness")
        if raw.get("readiness") in Readiness.values
        else "",
        "urgent": raw.get("urgent") is True,
        "risks": [
            _text(item, 200)
            for item in (raw.get("risks") if isinstance(raw.get("risks"), list) else [])
            if _text(item, 200)
        ][:3],
    }


@dataclass
class Outcome:
    result: dict
    transcript: str = ""
    model: str = ""


class AssistantTask(Protocol):
    def run(self, run: AssistantRun, kit: ProviderKit, audio: bytes) -> Outcome: ...


def _analyze(lead: Lead, kit: ProviderKit, transcript=""):
    model = kit.text_model()
    prompt = "История обращения ниже. Верни разбор по схеме.\n\n" + lead_dossier(
        lead, transcript
    )
    return clean_analysis(model.complete_json(SYSTEM, prompt, SCHEMA)), model.model


class LeadAnalysis:
    def run(self, run, kit, audio):
        result, model = _analyze(run.lead, kit, "")
        return Outcome(result=result, model=model)


class CallAnalysis:
    """Распознать запись звонка, затем разобрать историю вместе с ней."""

    def run(self, run, kit, audio):
        transcriber = kit.transcriber()
        if transcriber is None:
            raise ProviderError("transcription_unavailable", False)
        transcript = transcriber.transcribe(audio, run.audio_name or "call.mp3")
        result, model = _analyze(run.lead, kit, transcript)
        return Outcome(result=result, transcript=transcript, model=model)


TASKS: dict[str, AssistantTask] = {
    AssistantRun.Kind.ANALYSIS: LeadAnalysis(),
    AssistantRun.Kind.CALL: CallAnalysis(),
}
