"""Обезличивание текста перед отправкой в модель.

Телефоны и почта заменяются метками, имена клиента и контактных лиц — их
ролью («Пациент», «Мать»). Для разбора ситуации этого достаточно, а модели
не нужны данные, по которым можно узнать человека.

Ограничение: имена заменяются в той форме, в какой записаны в карточке;
склонённые формы («Марии») распознаются не всегда. Поэтому внешний провайдер
включается только с отдельного согласия компании.
"""

import re

PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{6,}\d(?!\w)")
# Меньше цифр — дата или время в истории («01.12 10:30»), а не номер.
MIN_PHONE_DIGITS = 9


def _mask_phone(match):
    digits = sum(ch.isdigit() for ch in match.group())
    return "[телефон]" if digits >= MIN_PHONE_DIGITS else match.group()


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


class Redactor:
    def __init__(self, names: dict[str, str]):
        # Длинные имена первыми: «Иванова Мария» заменяется раньше «Мария».
        self.names = sorted(
            ((name.strip(), role) for name, role in names.items() if name.strip()),
            key=lambda item: -len(item[0]),
        )
        self.patterns = [
            (re.compile(rf"(?<!\w){re.escape(part)}(?!\w)", re.IGNORECASE), role)
            for name, role in self.names
            for part in (name, *name.split())
            if len(part) >= 3
        ]

    def __call__(self, text: str) -> str:
        text = EMAIL.sub("[почта]", text or "")
        text = PHONE.sub(_mask_phone, text)
        for pattern, role in self.patterns:
            text = pattern.sub(role, text)
        return text
