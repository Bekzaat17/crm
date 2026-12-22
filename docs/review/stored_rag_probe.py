"""Проверка опубликованной базы после перезапуска без повторной векторизации."""

from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from unittest.mock import patch

from crm.assistant import knowledge, semantic
from crm.assistant.models import AssistantSettings, KnowledgeVector
from crm.models import Organization
from django.db import connection, connections
from django.test import TransactionTestCase


class Stored(TransactionTestCase):
    def test_storage(self):
        if connection.vendor != "postgresql":
            self.skipTest("Нужна тестовая PostgreSQL")
        self.assertTrue(semantic.installed())
        owners = Organization.objects.bulk_create(
            [Organization(name=f"org{i}") for i in range(100)]
        )
        configs = AssistantSettings.objects.bulk_create(
            [
                AssistantSettings(
                    organization=o,
                    features={"semantic": True, "knowledge": True},
                    knowledge=[
                        dict(
                            title=f"Центр {i} · Курс {j}",
                            text=f"Стоимость курса {j} на 30 дней {300000 + i * 100 + j} тенге",
                            branch_id="",
                        )
                        for j in range(60)
                    ],
                )
                for i, o in enumerate(owners)
            ]
        )

        def index(i):
            semantic.publish(configs[i].pk, configs[i].version)

        def search(i):
            cfg = configs[i]
            start = monotonic()
            rows, used = knowledge.retrieve(
                cfg.pk, "", cfg.knowledge, "Какая стоимость курса?", True
            )
            self.assertTrue(used)
            self.assertTrue(rows)
            self.assertTrue(all(r["title"].startswith(f"Центр {i} ·") for r in rows))
            return monotonic() - start

        def execute(fn):
            def process(part):
                try:
                    return [fn(i) for i in range(part, 100, 8)]
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=8) as pool:
                return [item for batch in pool.map(process, range(8)) for item in batch]

        start = monotonic()
        execute(index)
        self.assertEqual(KnowledgeVector.objects.count(), 6000)
        print("INDEX", round(monotonic() - start, 2), flush=True)
        semantic.encoder.cache_clear()
        start = monotonic()
        with patch.object(
            semantic.Encoder, "passage", side_effect=AssertionError("Повторный расчёт")
        ):
            values = execute(search)
        print(
            "STORED",
            len(values),
            round(monotonic() - start, 2),
            "p95",
            round(sorted(values)[94], 3),
            flush=True,
        )
