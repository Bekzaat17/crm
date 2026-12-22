"""Только тестовая БД CRM. Отдельные исполнители, контролируемый разрыв аренды."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

from crm.assistant import billing, credits, router, services, worker
from crm.assistant.models import AssistantRun, AssistantSettings, UsageAttempt
from crm.models import Membership, Organization, User
from crm.tests.test_assistant import FakeKit, FakeModel
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

DB = "test_rehubpro_crm"


def config():
    if connection.vendor != "postgresql" or connection.settings_dict["NAME"] != DB:
        raise RuntimeError("Только временная БД CRM")
    orgs = Organization.objects.values_list("pk", flat=True)
    policy = dict(
        valid_until="2099-01-01",
        fx=500,
        net_credit=2500000,
        day_cap=10**11,
        company_day=10**9,
        dialog_day=10**8,
        parallel=8,
        multiplier=3,
        call_cap=10**8,
        rates={
            "ollama/fake-model": dict(input=250000, output=2000000, max_input=16000)
        },
        profiles={
            "local": dict(
                day_cap=10**11,
                month_cap=10**12,
                parallel=8,
                account="gpu",
                bounded=True,
            )
        },
        organizations={str(pk): ["summary"] for pk in orgs},
    )
    return override_settings(
        CRM_AI={},
        AI_COMMERCIAL=True,
        AI_PROFILES=json.dumps(dict(local=dict(provider="ollama", model="fake-model"))),
        AI_POLICY=json.dumps(policy),
    )


def child(phase):
    with config():
        if phase == "claim":
            for i in range(10):
                job = worker.queue.claim()
                if i == 0:
                    billing.begin(job, "text", "fake-model")
            return
        model = FakeModel()
        model.usage = (2000, 0, 300)
        worker.process_all(FakeKit(model), limit=150)


def launch(phase):
    subprocess.run(
        [
            sys.executable,
            "manage.py",
            "shell",
            "-c",
            f"import restart_probe as r;r.child('{phase}')",
        ],
        env={**os.environ, "CRM_DB_NAME": DB},
        check=True,
        timeout=180,
    )


class Recovery(TransactionTestCase):
    def test_restart(self):
        if connection.vendor != "postgresql":
            self.skipTest("Нужна PostgreSQL")
        orgs = Organization.objects.bulk_create(
            [Organization(name=f"Restart {i}") for i in range(100)]
        )
        actor = User.objects.create_user(email="qa@restart.test", name="QA")
        Membership.objects.bulk_create(
            [Membership(organization=o, user=actor, role="owner") for o in orgs]
        )
        AssistantSettings.objects.bulk_create(
            [
                AssistantSettings(
                    organization=o,
                    features={"summary": True},
                    routing={"default": "local"},
                )
                for o in orgs
            ]
        )
        with config():
            quote = billing.price(router.profile("local"), "summary")["credits"]
            for org in orgs:
                credits.fund(org.pk, 1000, str(org.pk), 250000)
                services.summary(actor, org.pk, quote, uuid4())
            launch("claim")
            self.assertEqual(
                AssistantRun.objects.filter(status="sending").update(
                    lease_until=timezone.now() - timedelta(seconds=1)
                ),
                10,
            )
            disputed = UsageAttempt.objects.get()
            # Сначала классифицируем одну неопределённую отправку и снимаем спор по документу.
            from django.core.management import call_command

            AssistantRun.objects.exclude(pk=disputed.run_id).update(
                next_attempt_at=timezone.now() + timedelta(minutes=2),
                lease_until=timezone.now() + timedelta(minutes=2),
            )
            worker.process_one(FakeKit(FakeModel()))
            disputed.refresh_from_db()
            self.assertEqual(disputed.state, "unknown")
            call_command(
                "ai_control",
                "resolve",
                attempt=disputed.pk,
                cost=0,
                evidence="test-invoice",
                no_charge=True,
            )
            AssistantRun.objects.filter(status="pending").update(
                next_attempt_at=timezone.now(), lease_until=None
            )
            AssistantRun.objects.filter(status="sending").update(
                lease_until=timezone.now() - timedelta(seconds=1)
            )
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(launch, ["drain"] * 4))
            self.assertEqual(AssistantRun.objects.filter(status="done").count(), 99)
            self.assertEqual(UsageAttempt.objects.count(), 100)
            self.assertEqual(UsageAttempt.objects.values("run").distinct().count(), 100)
            self.assertEqual(
                sum(disputed.run.entries.values_list("amount", flat=True)), 0
            )
            print("RESTART 99 completed, 1 reconciled, 0 repeated", flush=True)
