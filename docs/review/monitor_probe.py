"""Измерение опроса 100 каналов в PostgreSQL с искусственной задержкой WAHA."""

import json
import time
import uuid
from collections import Counter
from unittest.mock import patch

from crm.assistant import credits, services
from crm.assistant.models import AssistantSettings, UsageAttempt
from crm.channels import pairing, waha
from crm.channels.models import ChannelAccount
from crm.core.errors import ApiError
from crm.models import Branch, Membership, Organization, User
from django.core.management import call_command
from django.test import TransactionTestCase, override_settings


class Monitor(TransactionTestCase):
    def test_poll(self):
        nodes = {
            str(i): dict(
                url=f"http://127.0.0.1:{4100 + i}", key=f"synthetic-123456789-{i}"
            )
            for i in range(100)
        }
        actor = User.objects.create_user(email="test@example.test", name="QA")
        numbers = {}
        calls = Counter()
        with self.settings(WAHA_NODES=json.dumps(nodes)):
            for i in range(100):
                org = Organization.objects.create(name=str(i))
                Membership.objects.create(user=actor, organization=org, role="owner")
                b = Branch.objects.create(organization=org, name="test")
                a = pairing.reserve(actor, org.pk, {"branch_id": str(b.pk)})
                phone = f"7700{i:07d}"
                pairing.sync_state(a, "WORKING", phone)
                numbers[str(a.pk)] = phone
            from datetime import timedelta

            from django.utils import timezone

            ChannelAccount.objects.update(
                created_at=timezone.now() - timedelta(hours=1)
            )

            def session(c):
                calls["status"] += 1
                if slow and numbers[c.tag].endswith("0"):
                    time.sleep(1)
                    raise ApiError("timeout", 503)
                time.sleep(0.05)
                return dict(
                    status="WORKING",
                    me=dict(id=numbers[c.tag] + "@c.us"),
                    config=dict(noweb=dict(store=dict(enabled=True))),
                )

            def history(*args):
                calls["history"] += 1
                time.sleep(0.05)
                return []

            with (
                patch.object(waha.Client, "session", session),
                patch.object(waha.Client, "history", history),
            ):
                for slow in (False, True):
                    calls.clear()
                    start = time.monotonic()
                    pairing.monitor()
                    self.assertEqual(
                        ChannelAccount.objects.filter(is_active=True).count(),
                        90 if slow else 100,
                    )
                    print(
                        "SLOW",
                        slow,
                        "seconds",
                        round(time.monotonic() - start, 2),
                        calls,
                        "active",
                        ChannelAccount.objects.filter(is_active=True).count(),
                        flush=True,
                    )

            # Короткие страницы, одинаковые ID между компаниями, срыв первого запроса на десяти узлах.
            from crm.conversations.models import Conversation, Message
            from crm.models import Lead
            from crm.sales.setup import prepare_company

            for org in Organization.objects.all():
                prepare_company(org)
            stamp = int(time.time()) - 120
            slow = False
            calls.clear()

            def backlog(client, start, end, offset, limit):
                calls["pages"] += 1
                return [
                    {
                        "id": f"id{i}",
                        "timestamp": stamp + i,
                        "from": "77001112233@c.us",
                        "fromMe": False,
                        "body": f"{client.tag}/{i}",
                    }
                    for i in range(offset, min(offset + 25, 51))
                ]

            def local_session(client):
                return dict(
                    status="WORKING",
                    me=dict(id=numbers[client.tag] + "@c.us"),
                    config=dict(noweb=dict(store=dict(enabled=True))),
                )

            with (
                patch.object(waha.Client, "session", local_session),
                patch.object(waha.Client, "history", backlog),
            ):
                begin = time.monotonic()
                for _ in range(5):
                    pairing.monitor()
                    if not ChannelAccount.objects.filter(
                        recovery__end__isnull=False
                    ).exists():
                        break
                print("BACKLOG", round(time.monotonic() - begin, 2), calls, flush=True)
                self.assertEqual(Message.objects.count(), 5100)
                self.assertEqual(Conversation.objects.count(), 100)
                self.assertEqual(Lead.objects.count(), 100)
                self.assertEqual(
                    ChannelAccount.objects.filter(recovery__restored=51).count(), 100
                )
                for owner, mid, body in Message.objects.values_list(
                    "conversation__account_id", "external_id", "text"
                ):
                    self.assertEqual(body, f"{owner}/{mid[2:]}")
                begin = time.monotonic()
                pairing.monitor()
                self.assertEqual(Message.objects.count(), 5100)
                self.assertEqual(
                    ChannelAccount.objects.filter(recovery__restored=51).count(), 100
                )
                self.assertFalse(
                    ChannelAccount.objects.filter(
                        recovery__error__isnull=False
                    ).exists()
                )
                print("RECHECK", round(time.monotonic() - begin, 2), flush=True)


@override_settings(
    CRM_AI={"provider": "openai", "model": "fake-model", "api_key": "synthetic"}
)
class FinancialRace(TransactionTestCase):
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
            day_cap=3800000,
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

        with self.settings(AI_POLICY=json.dumps(policy)):
            jobs = []
            for org in orgs:
                AssistantSettings.objects.create(
                    organization=org, allow_external=True, features={"report": True}
                )
                credits.fund(org.pk, 1000, str(org.pk), 250000)
                jobs.append(
                    bridge.reserve(
                        org.pk, user, services.configured_kit(), "report", uuid.uuid4()
                    )
                )
            with ThreadPoolExecutor(max_workers=20) as pool:
                accepted = sum(pool.map(claim, jobs))
                print("FINANCE", accepted, len(jobs))
                self.assertEqual(accepted, 1)
        self.assertEqual(UsageAttempt.objects.count(), 1)
