"""Стандартные цены OpenAI в микродолларах за миллион токенов.

Сверять с https://developers.openai.com/api/docs/models/<имя> при обновлении
политики. Только короткий текстовый контекст, без приоритетной обработки.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    snapshot: str
    input: int
    cached: int
    output: int

    def rates(self):
        return dict(input=self.input, cached=self.cached, output=self.output)


WHISPER_MINUTE = 6_000  # Микродоллары за минуту whisper-1.

OPENAI = {
    "gpt-5-nano": Model("gpt-5-nano-2025-08-07", 50_000, 5_000, 400_000),
    "gpt-5-mini": Model("gpt-5-mini-2025-08-07", 250_000, 25_000, 2_000_000),
    "gpt-5.4-mini": Model("gpt-5.4-mini-2026-03-17", 750_000, 75_000, 4_500_000),
    "gpt-5.2": Model("gpt-5.2-2025-12-11", 1_750_000, 175_000, 14_000_000),
    "gpt-5.4": Model("gpt-5.4-2026-03-05", 2_500_000, 250_000, 15_000_000),
    "gpt-5.5": Model("gpt-5.5-2026-04-23", 5_000_000, 500_000, 30_000_000),
}


def standard(model):
    return OPENAI.get(model) or next(
        (spec for spec in OPENAI.values() if spec.snapshot == model), None
    )
