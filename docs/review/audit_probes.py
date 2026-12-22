"""Диагностика только в тестовой БД Django. Внешних вызовов нет."""

import hmac
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import local

from crm.assistant import credits, worker
from crm.assistant.models import AssistantRun, AssistantSettings
from crm.assistant.providers import ProviderError
from crm.channels import pairing
from crm.channels.providers import kit_for
from crm.conversations.models import Conversation, Message
from crm.models import Branch, Lead, Membership, Organization, User
from crm.sales.setup import prepare_company
from crm.tests.test_assistant import (
    OLLAMA_WITH_SPEECH,
    AssistantFixtures,
    FakeKit,
    FakeModel,
    FakeTranscriber,
)
from django.db import connections
from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone


@override_settings(CRM_AI=OLLAMA_WITH_SPEECH)
class Meter(AssistantFixtures):
    def test_retries(self):
        self.enable()
        self.assertEqual(self.upload().status_code, 201)
        kit = FakeKit(
            FakeModel(error=ProviderError("invalid_json", True)), FakeTranscriber()
        )
        for _ in range(4):
            AssistantRun.objects.update(next_attempt_at=timezone.now())
            worker.process_one(kit)
        self.assertEqual((len(kit.speech.received), len(kit.model.prompts)), (1, 1))
        print(
            "AUDIO",
            len(kit.speech.received),
            "TEXT",
            len(kit.model.prompts),
            credits.snapshot(self.org.pk, self.owner.pk),
            flush=True,
        )

    def test_pending_after_limit(self):
        self.enable()
        self.assertEqual(self.analyze().status_code, 201)
        AssistantSettings.objects.update(company_limit=0)
        kit = FakeKit()
        worker.process_one(kit)
        self.assertFalse(kit.model.prompts)
        print("PENDING AFTER ZERO", len(kit.model.prompts), flush=True)

    def test_reference(self):
        from crm.core.errors import ApiError

        self.assertTrue(credits.fund(self.org.pk, 1000, "same"))
        with self.assertRaises(ApiError) as error:
            credits.fund(self.foreign.pk, 1000, "same")
        self.assertEqual(error.exception.status, 409)


class Burst(TransactionTestCase):
    def test_webhooks(self):
        count = 100
        poolsize = 10
        actor = User.objects.create_user(email="synthetic@test.invalid", name="Тест")
        nodes = {
            str(i): {
                "url": f"http://127.0.0.1:{4100 + i}",
                "key": f"synthetic-123456789-{i}",
            }
            for i in range(count)
        }
        accounts = []
        threads = local()
        with self.settings(WAHA_NODES=json.dumps(nodes)):
            for i in range(count):
                org = Organization.objects.create(name=f"Тест {i}")
                Membership.objects.create(user=actor, organization=org, role="owner")
                b = Branch.objects.create(organization=org, name="Тест")
                prepare_company(org)
                a = pairing.reserve(actor, org.pk, {"branch_id": str(b.pk)})
                number = f"7700{i:07d}"
                pairing.sync_state(a, "WORKING", number)
                accounts.append(
                    (str(a.pk), number, kit_for(a).credentials["hook"].encode())
                )

            def post(idx):
                if not hasattr(threads, "client"):
                    threads.client = Client()
                account, me, key = accounts[idx % count]
                payload = {
                    "from": "77011111111@c.us",
                    "fromMe": False,
                    "id": f"m{idx // count}",
                    "body": "Тест",
                    "timestamp": int(time.time()),
                }
                body = json.dumps(
                    {
                        "event": "message.any",
                        "session": "default",
                        "me": {"id": me + "@c.us"},
                        "payload": payload,
                    }
                ).encode()
                start = time.perf_counter()
                r = threads.client.post(
                    f"/api/channels/{account}/webhook/",
                    data=body,
                    content_type="application/json",
                    HTTP_X_WEBHOOK_HMAC=hmac.digest(key, body, "sha512").hex(),
                )
                return (
                    r.status_code,
                    r.json().get("accepted"),
                    time.perf_counter() - start,
                )

            def chunk(batch):
                try:
                    return [post(i) for i in batch]
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=poolsize) as pool:
                for label, batch in [
                    ("new", range(count)),
                    ("repeat", range(count, 10 * count)),
                    ("duplicate", range(count)),
                ]:
                    t = time.perf_counter()
                    results = [
                        r
                        for group in pool.map(
                            chunk, [batch[k::poolsize] for k in range(poolsize)]
                        )
                        for r in group
                    ]
                    duration = time.perf_counter() - t
                    print(
                        label,
                        Counter((s, a) for s, a, _ in results),
                        "seconds",
                        round(duration, 2),
                        "events/s",
                        round(len(batch) / duration, 1),
                        "p95 ms",
                        round(
                            sorted(d for _, _, d in results)[int(len(batch) * 0.95) - 1]
                            * 1000
                        ),
                        flush=True,
                    )
            self.assertEqual(Conversation.objects.count(), count)
            self.assertEqual(Lead.objects.count(), count)
            self.assertEqual(Message.objects.count(), 1000)
            for chat in Conversation.objects.select_related("account", "lead"):
                self.assertEqual(chat.organization_id, chat.account.organization_id)
                self.assertEqual(chat.lead.organization_id, chat.organization_id)
                self.assertEqual(chat.messages.count(), 10)
            # 100 номеров пропустили одинаковый ID в разных центрах.
            from datetime import timedelta
            from unittest.mock import patch

            from crm.channels.models import ChannelAccount
            from crm.channels.waha import Client as WahaClient

            mapping = {key: phone for key, phone, _ in accounts}
            ChannelAccount.objects.update(
                created_at=timezone.now() - timedelta(hours=1)
            )

            def session(client):
                return dict(
                    status="WORKING",
                    me={"id": mapping[client.tag] + "@c.us"},
                    config={"noweb": {"store": {"enabled": True}}},
                )

            def history(client, start, end, offset, limit):
                if offset:
                    return []
                return [
                    {
                        "from": "77011111111@c.us",
                        "fromMe": False,
                        "id": "missing",
                        "timestamp": end - 1,
                        "body": "restored " + client.tag,
                    }
                ]

            with (
                patch.object(WahaClient, "session", session),
                patch.object(WahaClient, "history", history),
            ):
                pairing.monitor()
                pairing.monitor()
            self.assertEqual(Message.objects.count(), 1100)
            self.assertEqual(Lead.objects.count(), count)
            for msg in Message.objects.filter(external_id="missing").select_related(
                "conversation"
            ):
                self.assertEqual(
                    msg.text, "restored " + str(msg.conversation.account_id)
                )
            self.assertEqual(
                ChannelAccount.objects.filter(recovery__restored=1).count(), 100
            )
