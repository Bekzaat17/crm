"""Измерение локальной E5 без сетевых запросов и записей в БД."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from crm.assistant import knowledge, semantic
from django.conf import settings


def lookup(i):
    rows = [
        dict(
            title=f"Отделение {i} · Программа {j}",
            text=f"Стоимость пакета {j} для отделения {i} на 30 дней {300000 + j * 1000} тенге. Включено питание и проживание.",
            branch_id="",
        )
        for j in range(60)
    ]
    t = monotonic()
    found, mode = knowledge.retrieve(i, "", rows, "Какая стоимость программы?", True)
    assert found and all(r["title"].startswith(f"Отделение {i} ·") for r in found)
    return mode, monotonic() - t


def run():
    assert semantic.installed()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for cycle in range(2):
            t = monotonic()
            values = list(pool.map(lookup, range(100)))
            print(
                "E5",
                cycle + 1,
                "seconds",
                round(monotonic() - t, 2),
                "semantic",
                sum(m for m, d in values),
                "p95",
                round(sorted(d for m, d in values)[94], 3),
                "cache",
                len(semantic.encoder(settings.RAG_MODEL_DIR).cache),
                flush=True,
            )
    rows = [
        dict(title="Тариф", text="Программа на месяц 400 000 тенге", branch_id=""),
        dict(
            title="Посещения",
            text="Родственники могут увидеть пациента по воскресеньям",
            branch_id="",
        ),
        dict(
            title="Питание", text="В столовой четыре приёма пищи в день", branch_id=""
        ),
    ]
    for q in [
        "Как добраться до вас?",
        "Сколько раз кормят?",
        "Бір айға қанша ақша керек?",
        "Когда можно приехать к сыну?",
        "Есть рассрочка?",
        "Какой у вас адрес? Цена за месяц?",
    ]:
        print(q, [r["title"] for r in knowledge.retrieve(1, "", rows, q, True)[0]])
