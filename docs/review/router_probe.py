"""Гонка за последний бюджет двух профилей на 100 компаниях."""

import json
import uuid
from unittest.mock import patch

from crm.assistant import credits
from crm.assistant.models import AssistantSettings, UsageAttempt
from crm.core.errors import ApiError
from django.core.management import call_command
from django.test import TransactionTestCase, override_settings


@override_settings(
    CRM_AI={"provider": "openai", "model": "fake-model", "api_key": "synthetic"}
)
class ProfileRace(TransactionTestCase):
    def test_all_worker_queries(self):
        call_command("run_worker", "--once")

    def test_only_one_center_takes_last_budget(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from crm.assistant import billing, bridge
        from crm.models import Organization, User
        from django.db import connection, connections

        if connection.vendor != "postgresql":
            self.skipTest("Нужны блокировки PostgreSQL")
        user = User.objects.create_user(email="synthetic@local.test", name="Тест")
        orgs = [Organization.objects.create(name=str(i)) for i in range(100)]
        policy = dict(
            valid_until="2099-01-01",
            fx=500,
            net_credit=2500000,
            day_cap=380000000,
            profiles={
                key: dict(day_cap=38000000, month_cap=3800000, parallel=10)
                for key in ("east", "west")
            },
            company_day=3800000,
            dialog_day=3800000,
            parallel=10,
            multiplier=3,
            call_cap=3800000,
            rates={
                "openai/fake-model": {
                    "input": 250000,
                    "output": 2000000,
                    "max_input": 16000,
                }
            },
            organizations={str(o.pk): ["report"] for o in orgs},
        )
        gate = Barrier(20)

        def claim(job):
            try:
                gate.wait(timeout=10)
                billing.begin(job, "text", "fake-model")
                return True
            except ApiError:
                return False
            finally:
                connections.close_all()

        from crm.assistant.router import resolve

        profiles = {
            key: dict(
                provider="openai", model="fake-model", api_key_env="CRM_AI_PROBE_KEY"
            )
            for key in ("east", "west")
        }
        with (
            patch.dict("os.environ", CRM_AI_PROBE_KEY="test-only"),
            self.settings(
                AI_POLICY=json.dumps(policy), AI_PROFILES=json.dumps(profiles)
            ),
        ):
            jobs = []
            for i, org in enumerate(orgs):
                account = AssistantSettings.objects.create(
                    routing={"default": ("east", "west")[i % 2]},
                    organization=org,
                    allow_external=True,
                    features={"report": True},
                )
                credits.fund(org.pk, 1000, str(org.pk), 250000)
                jobs.append(
                    bridge.reserve(
                        org.pk, user, resolve(account, "report"), "report", uuid.uuid4()
                    )
                )
            with ThreadPoolExecutor(max_workers=20) as pool:
                accepted = sum(pool.map(claim, jobs))
                print("ROUTER", accepted, len(jobs))
                self.assertEqual(accepted, 2)
        self.assertCountEqual(
            UsageAttempt.objects.values_list("profile", flat=True), ["east", "west"]
        )
