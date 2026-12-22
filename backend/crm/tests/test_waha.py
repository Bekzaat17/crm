import hmac
import json
import time
from unittest.mock import patch

from django.test import override_settings

from crm.channels import worker
from crm.channels.models import ChannelAccount
from crm.channels.providers import kit_for
from crm.channels.waha import Client
from crm.conversations.models import Conversation
from crm.core.errors import ApiError
from crm.tests.test_sales import SalesFixtures

ME = {"id": "77000000001@c.us"}
LIVE = {"status": "WORKING", "me": ME}
CHAT = "77000000002@c.us"


@override_settings(
    WAHA_NODES=json.dumps(
        {"slot": {"url": "http://localhost:3310", "key": "synthetic-123456789"}}
    )
)
class WhatsAppTests(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.path = self.url("channels/waha")
        response = self.post(self.path, {"branch_id": str(self.branch.pk)})
        self.assertEqual(response.status_code, 201, response.content)
        self.account = ChannelAccount.objects.get(pk=response.json()["id"])
        self.secret = kit_for(self.account).credentials["hook"]
        self.url_session = self.url(f"channels/{self.account.pk}/waha")

    def event(self, *, me=ME, secret=None, **changes):
        msg = {
            "from": CHAT,
            "fromMe": False,
            "body": "Здравствуйте",
            "id": "m1",
            "timestamp": int(time.time()),
            **changes,
        }
        data = json.dumps(
            {"event": "message.any", "session": "default", "me": me, "payload": msg}
        ).encode()
        signature = hmac.digest((secret or self.secret).encode(), data, "sha512").hex()
        return self.client.post(
            f"/api/channels/{self.account.pk}/webhook/",
            data=data,
            content_type="application/json",
            HTTP_X_WEBHOOK_HMAC=signature,
        )

    @patch.object(Client, "session", return_value=LIVE)
    def test_long_chat(self, session):
        from crm.conversations.models import Message

        self.event()
        chat = Conversation.objects.get()
        Message.objects.bulk_create(
            [
                Message(
                    conversation=chat, direction="in", text=str(i), fingerprint=str(i)
                )
                for i in range(1000)
            ]
        )
        url = "/api/" + self.url(f"leads/{chat.lead_id}/conversations") + "/"
        page = self.client.get(url).json()["items"][0]
        self.assertEqual(page["message_count"], 1001)
        messages = page["messages"]
        self.assertEqual(len(messages), 200)
        self.assertEqual(messages[-1]["text"], "999")
        while len(messages) < 1001:
            previous = self.client.get(url, {"before": messages[0]["id"]}).json()[
                "items"
            ]
            self.assertTrue(previous)
            messages = previous + messages
        self.assertEqual(
            [m["text"] for m in messages[1:]], [str(i) for i in range(1000)]
        )

    @override_settings(CRM_AI={"provider": "ollama", "model": "test-model"})
    @patch.object(Client, "session", return_value=LIVE)
    def test_manual_draft(self, session):
        from crm.assistant.models import AssistantSettings
        from crm.assistant.worker import process_one
        from crm.tests.test_assistant import FakeKit, FakeModel

        self.event()
        chat = Conversation.objects.get()
        path = self.url(f"conversations/{chat.pk}/draft")
        self.assertEqual(self.post(path, {"credits": 1}).status_code, 409)
        AssistantSettings.objects.create(organization=self.org, consultant_enabled=True)
        run = self.post(path, {"credits": 1}).json()["id"]
        process_one(FakeKit(FakeModel({"draft": "Здравствуйте", "handoff": False})))
        url = "/api/" + path + "/?run=" + run
        self.assertEqual(self.client.get(url).json()["text"], "Здравствуйте")
        self.assertEqual(chat.messages.count(), 1)
        self.event(id="m2", body="Ещё вопрос")
        self.assertEqual(self.client.get(url).status_code, 409)

    @patch.object(Client, "session")
    def test_monitor_quarantine_and_release(self, session):
        from datetime import timedelta

        from django.utils import timezone

        from crm.channels.pairing import monitor

        ChannelAccount.objects.update(created_at=timezone.now() - timedelta(minutes=22))
        session.side_effect = ApiError("offline", 502)
        monitor()
        self.account.refresh_from_db()
        self.assertEqual(self.account.waha_slot, "slot")
        self.assertTrue(self.account.last_error)
        session.side_effect = None
        session.return_value = None
        monitor()
        self.account.refresh_from_db()
        self.assertIsNone(self.account.waha_slot)

    def test_permissions_and_capacity(self):
        self.assertEqual(self.post(self.path, {}).status_code, 409)
        self.assertEqual(
            self.post(
                f"organizations/{self.foreign.id}/channels/{self.account.pk}/waha",
                {"action": "status"},
            ).status_code,
            404,
        )
        self.client.force_login(self.manager)
        self.assertEqual(self.post(self.path, {}).status_code, 403)
        self.assertEqual(
            self.post(self.url_session, {"action": "disconnect"}).status_code, 403
        )

    @patch.object(Client, "request")
    def test_foreign_session_not_deleted(self, request):
        request.return_value = {"config": {"metadata": {"crm": "other"}}}
        self.assertEqual(
            self.post(self.url_session, {"action": "disconnect"}).status_code, 409
        )
        self.assertEqual(request.call_count, 1)
        self.account.refresh_from_db()
        self.assertEqual(self.account.waha_slot, "slot")

    @patch.object(Client, "request")
    def test_pair_and_close(self, request):
        info = {
            "config": {"metadata": {"crm": str(self.account.pk)}},
            "status": "SCAN_QR_CODE",
        }
        request.side_effect = [None, {}, info, "image", info, {}]
        response = self.post(self.url_session, {"action": "start"})
        self.assertEqual(response.json()["qr"], "image")
        self.assertNotIn(self.secret, response.content.decode())
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(
            self.post(self.url_session, {"action": "disconnect"}).status_code, 200
        )
        self.assertEqual(self.event().status_code, 404)
        self.assertEqual(self.post(self.path, {}).status_code, 201)

    @patch.object(Client, "session", return_value=LIVE)
    def test_private_messages_and_phone_replies(self, session):
        self.assertEqual(self.event(secret="wrong").status_code, 403)
        session.assert_not_called()
        self.assertEqual(
            self.event(
                **{"from": "123456789@lid", "_data": {"key": {"remoteJidAlt": CHAT}}}
            ).json()["accepted"],
            1,
        )
        self.assertEqual(self.event().json()["accepted"], 0)
        self.assertEqual(self.event(me={"id": CHAT}, id="m2").json()["accepted"], 0)
        for extra in [
            {"from": "123456@g.us"},
            {"from": "status@broadcast"},
            {"participant": CHAT},
            {"_data": {"key": {"remoteJid": "123456@g.us"}}},
            {"fromMe": True, "to": CHAT, "source": "api"},
        ]:
            self.assertEqual(self.event(id="m2", **extra).json()["accepted"], 0)
        chat = Conversation.objects.get()
        self.assertEqual(chat.lead.branch, self.branch)
        self.assertEqual(chat.external_id, CHAT)
        self.assertEqual(
            self.event(id="m3", fromMe=True, source="app").json()["accepted"],
            1,
        )
        self.assertEqual(chat.messages.count(), 2)
        chat.lead.refresh_from_db()
        self.assertIsNone(chat.lead.awaiting_reply_since)

    @patch.object(Client, "session", return_value=LIVE)
    def test_reply_and_change_of_number(self, session):
        self.event()
        chat = Conversation.objects.get()
        response = self.post(
            self.url(f"conversations/{chat.pk}/reply"), {"text": "Ответ"}
        )
        self.assertEqual(response.status_code, 201, response.content)
        with patch.object(Client, "request", return_value={"id": "sent"}) as request:
            self.assertTrue(worker.deliver_one())
            request.assert_called_once_with(
                "POST",
                "/api/sendText",
                {"session": "default", "chatId": CHAT, "text": "Ответ"},
            )
            session.return_value = {"status": "WORKING", "me": {"id": CHAT}}
            with self.assertRaises(ApiError):
                Client(self.account).send("77000000001", CHAT, "Ответ")
            self.assertEqual(request.call_count, 1)
        self.assertEqual(
            self.post(self.url_session, {"action": "status"}).json()["state"],
            "MISMATCH",
        )
        self.account.refresh_from_db()
        self.assertFalse(self.account.is_active)

    @patch.object(Client, "session", return_value=LIVE)
    def test_same_message_gains_phone(self, session):
        self.event(**{"from": "123456789@lid"})
        self.event(
            **{"from": "123456789@lid", "_data": {"key": {"remoteJidAlt": CHAT}}}
        )
        self.event(id="second", **{"from": "123456789@lid"})
        chat = Conversation.objects.get()
        self.assertEqual(chat.external_id, CHAT)
        self.assertEqual(chat.messages.count(), 2)

    @patch.object(Client, "session", return_value=LIVE)
    def test_crash_after_send(self, session):
        from django.utils import timezone

        from crm.channels.models import ChannelDelivery

        self.event()
        chat = Conversation.objects.get()
        self.post(self.url(f"conversations/{chat.pk}/reply"), {"text": "Ответ"})
        with patch.object(Client, "send", return_value={"id": "sent"}) as send:
            with (
                patch.object(worker, "_sent", side_effect=RuntimeError("crash")),
                self.assertRaises(RuntimeError),
            ):
                worker.deliver_one()
            ChannelDelivery.objects.update(lease_until=timezone.now())
            worker.deliver_one()
            send.assert_called_once()
            self.assertEqual(ChannelDelivery.objects.get().status, "unknown")

    @patch.object(Client, "session", return_value=LIVE)
    def test_greeting_handoff(self, session):
        from django.utils import timezone

        from crm.assistant.models import AssistantSettings
        from crm.channels.models import ChannelDelivery

        AssistantSettings.objects.create(organization=self.org, features={"auto": True})
        self.post(self.url_session, {"action": "status"})
        with self.settings(
            AI_POLICY=json.dumps({"organizations": {str(self.org.pk): ["auto"]}})
        ):
            self.assertEqual(
                self.post(
                    self.url_session, {"action": "auto", "enabled": True}
                ).status_code,
                200,
            )
            self.event()
            self.assertEqual(ChannelDelivery.objects.count(), 1)
            self.event(id="human", body="Нужен сотрудник")
            ChannelDelivery.objects.update(next_attempt_at=timezone.now())
            with patch.object(Client, "send") as send:
                worker.deliver_one()
                send.assert_not_called()

    @override_settings(CRM_AI={"provider": "ollama", "model": "test-model"})
    @patch.object(Client, "session", return_value=LIVE)
    def test_live_assistant_after_manager_reply(self, session):
        from django.utils import timezone

        from crm.assistant.models import AssistantRun, AssistantSettings, ReviewRequest
        from crm.assistant.worker import process_all
        from crm.tests.test_assistant import ANSWER, FakeKit, FakeModel

        AssistantSettings.objects.create(
            organization=self.org,
            enabled=True,
            features=dict(background=True, autofill=True, autotask=True),
            feature_limits=dict(background=2),
        )
        self.history_fixture()
        self.replay([self.history_message(1, body="История")])
        self.assertFalse(ReviewRequest.objects.exists())
        chat = Conversation.objects.get()
        self.assertEqual(
            self.post(
                self.url(f"conversations/{chat.pk}/reply"),
                {"text": "Что вас интересует?"},
            ).status_code,
            201,
        )
        with patch.object(Client, "request", return_value={"id": "sent"}):
            self.assertTrue(worker.deliver_one())
        chat.refresh_from_db()
        self.assertTrue(chat.auto_paused)
        for _ in range(2):
            self.event(
                id="new1",
                timestamp=int(time.time()) + 2,
                body="У меня алкогольная зависимость. Я согласен на лечение.",
            )
        self.assertEqual(ReviewRequest.objects.update(due=timezone.now()), 1)
        model = FakeModel(
            dict(ANSWER, urgent=False, readiness="agrees", addiction="alcohol")
        )
        process_all(FakeKit(model))
        self.assertEqual(len(model.prompts), 1)
        run = AssistantRun.objects.get()
        self.assertEqual(
            (run.lead.addiction, run.lead.readiness), ("alcohol", "agrees")
        )
        self.assertEqual(run.lead.follow_up_tasks.count(), 1)
        self.assertEqual(chat.messages.filter(direction="out").count(), 1)

    def history_fixture(self):
        from datetime import timedelta

        from django.utils import timezone

        from crm.channels.pairing import sync_state

        ChannelAccount.objects.update(created_at=timezone.now() - timedelta(hours=2))
        _, self.account = sync_state(self.account, "WORKING", "77000000001")
        self.info = dict(LIVE, config={"noweb": {"store": {"enabled": True}}})
        self.base = int(time.time()) - 300

    def history_message(self, i, **fields):
        return {
            "timestamp": self.base + i,
            "id": f"x{i}",
            "from": CHAT,
            "fromMe": False,
            "body": "Здравствуйте",
            **fields,
        }

    def replay(self, rows):
        from crm.channels.recovery import recover

        with (
            patch.object(Client, "session", return_value=self.info),
            patch.object(
                Client, "history", side_effect=lambda a, b, o, n: rows[o : o + n]
            ),
        ):
            recover(self.account)
        self.account.refresh_from_db()

    def test_recovery_interrupted_then_live_duplicate(self):
        from crm.channels.models import ChannelDelivery, HistoryItem
        from crm.channels.recovery import recover
        from crm.conversations.models import Message

        self.history_fixture()
        rows = [self.history_message(i) for i in reversed(range(53))]
        with (
            patch.object(Client, "session", return_value=self.info),
            patch.object(
                Client, "history", side_effect=[rows[:50], ApiError("offline", 502)]
            ),
        ):
            recover(self.account)
        self.account.refresh_from_db()
        self.assertEqual(self.account.recovery["offset"], 50)
        self.assertNotIn("through", self.account.recovery)
        self.assertNotIn("Здравствуйте", HistoryItem.objects.first().payload)
        self.assertEqual(
            self.event(id="x52", timestamp=self.base + 52).json()["accepted"], 1
        )
        self.account.recovery.pop("retry")
        self.account.save(update_fields=["recovery"])
        self.replay(rows)
        self.replay(rows)
        self.assertEqual(Message.objects.count(), 53)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(self.account.recovery["restored"], 52)
        self.assertFalse(HistoryItem.objects.exists())
        self.assertFalse(ChannelDelivery.objects.exists())
        self.assertEqual(
            int(Conversation.objects.get().lead.awaiting_reply_since.timestamp()),
            self.base,
        )

    def test_recovery_phone_reply_new_chat_and_alias(self):
        from crm.conversations.models import Message

        self.history_fixture()
        lid = "123456789@lid"
        first = self.history_message(1, id="false_" + lid + "_abc", **{"from": lid})
        second = self.history_message(
            1,
            id="false_" + CHAT + "_abc",
            _data={"key": {"remoteJid": lid, "remoteJidAlt": CHAT}},
        )
        self.replay(
            [
                self.history_message(4, fromMe=True),
                self.history_message(3, body="", hasMedia=True),
                second,
                first,
            ]
        )
        chat = Conversation.objects.get()
        self.assertIsNone(chat.lead.awaiting_reply_since)
        self.assertEqual(chat.external_id, CHAT)
        self.assertEqual(Message.objects.count(), 3)
        self.assertTrue(chat.messages.filter(has_attachment=True).exists())
        self.replay(
            [
                self.history_message(6),
                self.history_message(5, **{"from": "123456789@g.us"}),
            ]
        )
        chat.lead.refresh_from_db()
        self.assertEqual(int(chat.lead.awaiting_reply_since.timestamp()), self.base + 6)
        self.assertEqual(Conversation.objects.count(), 1)

    def test_recovery_wrong_session_and_missing_store(self):
        from crm.channels.recovery import recover

        self.history_fixture()
        with (
            patch.object(
                Client,
                "session",
                side_effect=[self.info, dict(self.info, me={"id": CHAT})],
            ),
            patch.object(Client, "history", return_value=[self.history_message(1)]),
        ):
            recover(self.account)
        self.account.refresh_from_db()
        self.assertNotIn("through", self.account.recovery)
        self.assertFalse(self.account.history_items.exists())
        self.account.recovery = {}
        self.account.save(update_fields=["recovery"])
        self.info = LIVE
        self.replay([])
        self.assertIn("выключено", self.account.recovery["error"])
        self.assertTrue(self.account.is_active)

    def test_recovery_lease_and_reconnect(self):
        from crm.channels import pairing, recovery

        self.history_fixture()
        self.replay([self.history_message(1)])
        self.assertTrue(recovery.claim(self.account))
        self.assertIsNone(recovery.claim(self.account))
        with patch.object(Client, "remove"):
            pairing.disconnect(self.owner, self.account)
        new = pairing.reserve(
            self.owner, self.org.pk, {"branch_id": str(self.branch.pk)}
        )
        _, self.account = pairing.sync_state(new, "WORKING", "77000000001")
        self.replay([self.history_message(2), self.history_message(1)])
        self.assertEqual(Conversation.objects.get().messages.count(), 2)
        self.assertEqual(self.account.recovery["restored"], 2)

    def test_delayed_history_after_outage(self):
        self.history_fixture()
        self.replay([])
        state = self.account.recovery
        self.assertIn("repeat_at", state)
        delayed = self.history_message(0, timestamp=self.base - 3000)
        with patch(
            "crm.channels.recovery.time.time", return_value=state["repeat_at"] + 10
        ):
            self.replay([delayed])
        self.assertEqual(Conversation.objects.get().messages.count(), 1)
        self.assertNotIn("repeat_at", self.account.recovery)
