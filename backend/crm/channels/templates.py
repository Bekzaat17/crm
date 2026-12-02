"""Шаблоны WhatsApp: ответ клиенту, который писал больше суток назад.

Шаблон создаётся и одобряется в кабинете Meta; в CRM администратор вносит
его имя, язык и текст с переменными {{1}}, {{2}}… Менеджер выбирает шаблон
и заполняет переменные, в переписке сохраняется получившийся текст.
"""

import re

from crm.core.errors import ApiError
from crm.core.validation import clean_text

NAME = re.compile(r"^[a-z0-9_]{1,512}$")
LANGUAGE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")
VARIABLE = re.compile(r"\{\{(\d+)\}\}")
MAX_TEMPLATES = 20
MAX_TEXT = 1024
MAX_VALUE = 200


def variables(text):
    return len(set(VARIABLE.findall(text)))


def _clean_one(item):
    if not isinstance(item, dict):
        raise ApiError("Передайте список шаблонов.")
    name = str(item.get("name") or "").strip()
    language = str(item.get("language") or "ru").strip()
    text = clean_text(item.get("text"), "Текст шаблона", MAX_TEXT)
    if not NAME.match(name):
        raise ApiError(
            "Имя шаблона — как в кабинете Meta: латинские строчные буквы, цифры и «_»."
        )
    if not LANGUAGE.match(language):
        raise ApiError("Язык шаблона — код из кабинета Meta, например ru или en_US.")
    numbers = sorted({int(n) for n in VARIABLE.findall(text)})
    if numbers != list(range(1, len(numbers) + 1)):
        raise ApiError("Переменные шаблона нумеруются подряд: {{1}}, {{2}}…")
    return {"name": name, "language": language, "text": text}


def clean_templates(raw):
    if not isinstance(raw, list) or len(raw) > MAX_TEMPLATES:
        raise ApiError(f"Передайте список шаблонов (не больше {MAX_TEMPLATES}).")
    templates = [_clean_one(item) for item in raw]
    keys = [(t["name"], t["language"]) for t in templates]
    if len(set(keys)) != len(keys):
        raise ApiError("Шаблон с таким именем и языком уже есть.")
    return templates


def fill(templates, choice):
    """Выбранный шаблон с переменными → (данные для отправки, текст)."""
    if not isinstance(choice, dict):
        raise ApiError("Выберите шаблон.")
    template = next(
        (
            t
            for t in templates
            if t["name"] == choice.get("name")
            and t["language"] == choice.get("language", t["language"])
        ),
        None,
    )
    if template is None:
        raise ApiError("Шаблон не найден в настройках канала.")
    params = choice.get("params", [])
    if not isinstance(params, list) or len(params) != variables(template["text"]):
        raise ApiError("Заполните все поля шаблона.")
    # WhatsApp не принимает переносы строк и табуляцию в переменных.
    values = [
        " ".join(value.split())[:MAX_VALUE] if isinstance(value, str) else ""
        for value in params
    ]
    if not all(values):
        raise ApiError("Заполните все поля шаблона.")
    text = VARIABLE.sub(lambda m: values[int(m.group(1)) - 1], template["text"])
    payload = {
        "name": template["name"],
        "language": template["language"],
        "params": values,
    }
    return payload, text
