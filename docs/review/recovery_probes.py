"""Воспроизведение потери подтверждения и изменения адреса собеседника."""

import time
from unittest.mock import Mock, patch

from crm.channels import pairing, services, worker
from crm.channels.models import ChannelDelivery
from crm.channels.providers import kit_for
from crm.conversations.models import Conversation
from crm.tests.test_sales import SalesFixtures
from django.test import override_settings
from django.utils import timezone


@override_settings(
    WAHA_NODES='{"local":{"url":"http://localhost:3310","key":"synthetic-123456789"}}'
)
class Recovery(SalesFixtures):
    def setUp(self):
        super().setUp()
        account = pairing.reserve(self.owner, self.org.pk, {})
        _, self.account = pairing.sync_state(account, "WORKING", "77000000001")
        self.chat = "77000000002@c.us"

    def receive(self, sender, extra=None):
        msg = {
            "from": sender,
            "fromMe": False,
            "id": "same-message",
            "timestamp": int(time.time()),
            "body": "Тест",
            "_data": {"key": extra or {}},
        }
        item = kit_for(self.account).parse(
            {"event": "message.any", "session": "default", "payload": msg}
        )[0]
        return services.accept(self.account, item)

    def test_lid(self):
        self.receive("123456789@lid")
        self.receive("123456789@lid", {"remoteJidAlt": self.chat})
        self.assertEqual(Conversation.objects.count(), 1)
        print(
            "CHATS AFTER SAME MID WITH NEW ADDRESS",
            Conversation.objects.count(),
            flush=True,
        )

    def test_delivery(self):
        self.receive(self.chat)
        chat = Conversation.objects.get()
        services.reply(self.owner, self.org.pk, chat.pk, {"text": "Ответ"})
        transport = Mock()
        transport.send.return_value = {"id": "provider-id"}
        with patch.object(worker, "_sent", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                worker.deliver_one(transport)
        ChannelDelivery.objects.update(lease_until=timezone.now())
        worker.deliver_one(transport)
        transport.send.assert_called_once()
        print("SENDS AFTER CRASH", transport.send.call_count, flush=True)
