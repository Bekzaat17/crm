import hashlib
import hmac
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone

from crm.channels import worker
from crm.channels.graph import GraphError
from crm.channels.models import ChannelAccount, ChannelDelivery
from crm.channels.providers import Inbound, seal
from crm.channels.services import accept
from crm.conversations.models import Conversation, Message
from crm.core.tokens import digest
from crm.events import worker as events
from crm.events.types import EventType
from crm.models import (
    Branch,
    DomainEvent,
    Lead,
    Membership,
    Organization,
    OutboundMessage,
    TelegramLink,
)
from crm.notifications.telegram import TelegramError
from crm.sales.calls import log_call
from crm.sales.setup import prepare_company
from crm.tests.test_conversations import ImportFixtures, message
from crm.tests.test_notifications import CONFIGURED

HTTPS = "https://crm.example.test"
TOKEN = "123456:synthetic-telegram-token-abcdefghijklmn"


class FakeBot:
    instances = []

    def __init__(self, token=None, error=None):
        self.sent, self.webhooks, self.error = [], [], error
        FakeBot.instances.append(self)

    def get_me(self):
        return {"username": "rehab_test_bot"}

    def set_webhook(self, url, secret_token):
        self.webhooks.append((url, secret_token))

    def delete_webhook(self):
        self.webhooks.append(None)

    def send_message(self, chat_id, text):
        if self.error:
            raise self.error
        self.sent.append((chat_id, text))
        return {"message_id": 77}


class FakeGraph:
    def __init__(self, error=None):
        self.sent, self.templates, self.error = [], [], error

    def send_text(self, phone_number_id, to, text):
        if self.error:
            raise self.error
        self.sent.append((phone_number_id, to, text))
        return {"messages": [{"id": "wamid.reply"}]}

    def send_template(self, phone_number_id, to, name, language, params):
        self.templates.append((phone_number_id, to, name, language, params))
        return {"messages": [{"id": "wamid.template"}]}


IG_ACCOUNT = "17841400000000001"


class FakeInstagram:
    def __init__(self, token=None, error=None):
        self.sent, self.error = [], error

    def me(self):
        if self.error:
            raise self.error
        return {"user_id": IG_ACCOUNT, "username": "rehab_test"}

    def send_text(self, to, text):
        self.sent.append((to, text))
        return {"recipient_id": to, "message_id": "ig.reply"}


def telegram_update(update_id, text="Здравствуйте", chat_id=5001, chat_type="private"):
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": int(timezone.now().timestamp()),
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": chat_id, "first_name": "Тестовая", "last_name": "Мать"},
            "text": text,
        },
    }


@override_settings(FRONTEND_URL=HTTPS, **CONFIGURED)
class ChannelFixtures(ImportFixtures):
    def setUp(self):
        super().setUp()
        FakeBot.instances = []
        self.site = Client()

    def connect_telegram(self, **extra):
        with patch("crm.channels.providers.BotApiClient", FakeBot):
            return self.post(
                self.url("channels"),
                {"provider": "telegram_bot", "token": TOKEN, **extra},
            )

    def telegram(self):
        response = self.connect_telegram()
        self.assertEqual(response.status_code, 201, response.content)
        account = ChannelAccount.objects.get()
        _, secret = FakeBot.instances[-1].webhooks[-1]
        return account, secret

    def telegram_again(self):
        self.assertEqual(self.connect_telegram().status_code, 201)
        _, secret = FakeBot.instances[-1].webhooks[-1]
        return ChannelAccount.objects.get(is_active=True), secret

    def hook(self, account, payload, headers):
        return self.site.post(
            f"/api/channels/{account.id}/webhook/",
            data=json.dumps(payload),
            content_type="application/json",
            **headers,
        )

    def signed(self, payload, secret="synthetic-app-secret"):
        """Вебхук Meta, подписанный секретом приложения."""
        body = json.dumps(payload).encode()
        signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.site.post(
            f"/api/channels/{self.account.id}/webhook/",
            data=body,
            content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=f"sha256={signature}",
        )

    def reply(self, conversation, **data):
        return self.post(self.url(f"conversations/{conversation.id}/reply"), data)


class TelegramChannelTests(ChannelFixtures):
    def test_connect_sets_webhook_and_hides_token(self):
        account, secret = self.telegram()
        self.assertEqual(
            (account.name, account.external_id, account.source),
            ("@rehab_test_bot", "rehab_test_bot", "Telegram"),
        )
        url, _ = FakeBot.instances[-1].webhooks[-1]
        self.assertEqual(url, f"{HTTPS}/api/channels/{account.id}/webhook")
        self.assertEqual(account.webhook_secret_hash, digest(secret))
        self.assertNotIn(TOKEN, account.credentials)
        listed = self.client.get(f"/api/{self.url('channels')}/").content.decode()
        self.assertNotIn(TOKEN, listed)
        self.assertNotIn(secret, listed)

    def test_duplicate_bot_does_not_touch_working_webhook(self):
        self.telegram()
        duplicate = self.connect_telegram()
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(FakeBot.instances[-1].webhooks, [])

    def test_validation_and_permissions(self):
        bad = self.post(
            self.url("channels"), {"provider": "telegram_bot", "token": "x"}
        )
        self.assertEqual(bad.status_code, 400)
        self.client.force_login(self.manager)
        self.assertEqual(self.connect_telegram().status_code, 403)

    @override_settings(FRONTEND_URL="http://127.0.0.1:3100")
    def test_local_development_switches_to_polling(self):
        self.assertEqual(self.connect_telegram().status_code, 201)
        self.assertEqual(FakeBot.instances[-1].webhooks, [None])

    def test_first_message_opens_lead_and_repeats_are_ignored(self):
        account, secret = self.telegram()
        headers = {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret}
        self.assertEqual(
            self.hook(account, telegram_update(1), headers).json(), {"accepted": 1}
        )
        self.assertEqual(
            self.hook(account, telegram_update(1), headers).json(), {"accepted": 0}
        )
        self.hook(account, telegram_update(2, "Ещё вопрос"), headers)
        conversation = Conversation.objects.get(account=account)
        lead = conversation.lead
        self.assertEqual(
            (lead.title, lead.source, lead.client.name, lead.assignee),
            ("Сообщение в Telegram", "Telegram", "Тестовая Мать", self.owner_member),
        )
        self.assertIsNotNone(lead.awaiting_reply_since)
        self.assertEqual(conversation.messages.count(), 2)
        self.assertEqual(
            DomainEvent.objects.filter(type=EventType.MESSAGE_RECEIVED).count(), 2
        )
        inbox = self.client.get(f"/api/{self.url('inbox')}/").json()["items"]
        self.assertIn(str(lead.id), [i["id"] for i in inbox])

    def test_forged_and_group_updates_are_rejected(self):
        account, secret = self.telegram()
        forged = self.hook(
            account, telegram_update(1), {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": "x"}
        )
        self.assertEqual(forged.status_code, 403)
        group = self.hook(
            account,
            telegram_update(2, chat_type="group"),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        self.assertEqual(group.json(), {"accepted": 0})
        ChannelAccount.objects.update(is_active=False)
        disabled = self.hook(
            account,
            telegram_update(3),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        self.assertEqual(disabled.status_code, 404)
        self.assertFalse(Conversation.objects.filter(account=account).exists())

    def test_restriction_applies_to_queued_and_new_replies(self):
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        conversation = Conversation.objects.get(account=account)
        path = self.url(f"conversations/{conversation.pk}/reply")
        self.assertEqual(self.post(path, {"text": "Тест"}).status_code, 201)
        Lead.objects.filter(pk=conversation.lead_id).update(contact_target="none")
        self.assertEqual(self.post(path, {"text": "Тест"}).status_code, 409)
        bot = FakeBot()
        worker.deliver_all(bot)
        self.assertEqual(bot.sent, [])
        self.assertEqual(ChannelDelivery.objects.get().status, "failed")

    def test_reply_goes_through_queue_and_answers_client(self):
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        conversation = Conversation.objects.get(account=account)
        response = self.post(
            self.url(f"conversations/{conversation.id}/reply"), {"text": "Добрый день!"}
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["delivery"], "pending")
        lead = Lead.objects.get(pk=conversation.lead_id)
        self.assertIsNone(lead.awaiting_reply_since)
        self.assertIsNotNone(lead.first_response_at)
        bot = FakeBot()
        self.assertEqual(worker.deliver_all(bot), 1)
        self.assertEqual(bot.sent, [(5001, "Добрый день!")])
        reply = Message.objects.get(direction="out")
        self.assertEqual((reply.external_id, reply.delivery.status), ("77", "sent"))

    def test_blocked_bot_fails_and_rate_limit_retries(self):
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        conversation = Conversation.objects.get(account=account)
        for text in ("Первое", "Второе"):
            self.post(
                self.url(f"conversations/{conversation.id}/reply"), {"text": text}
            )
        worker.deliver_one(FakeBot(error=TelegramError(429, "http_429", 5)))
        worker.deliver_one(FakeBot(error=TelegramError(403, "http_403")))
        statuses = sorted(ChannelDelivery.objects.values_list("status", "last_error"))
        self.assertEqual(statuses, [("failed", "http_403"), ("retry", "http_429")])
        # Ответ не дошёл: клиент снова ждёт ответа и возвращается во «Входящие».
        lead = Lead.objects.get(pk=conversation.lead_id)
        self.assertIsNotNone(lead.awaiting_reply_since)

    def test_reconnecting_same_bot_continues_old_chats(self):
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        ChannelAccount.objects.update(is_active=False)
        again, new_secret = self.telegram_again()
        self.assertEqual(again.pk, account.pk)
        self.hook(
            again,
            telegram_update(2),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": new_secret},
        )
        self.assertEqual(Conversation.objects.filter(account=account).count(), 1)
        self.assertEqual(Lead.objects.filter(title="Сообщение в Telegram").count(), 1)
        old = self.hook(
            again, telegram_update(3), {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret}
        )
        self.assertEqual(old.status_code, 403)

    def test_manager_cannot_reply_in_hidden_lead_or_extension_chat(self):
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        conversation = Conversation.objects.get(account=account)
        imported = self.call(
            "imports", self.payload([message("Привет", external_id="x1")])
        )
        self.assertEqual(imported.status_code, 201)
        extension_chat = Conversation.objects.get(account__isnull=True)
        refused = self.post(
            self.url(f"conversations/{extension_chat.id}/reply"), {"text": "Ответ"}
        )
        self.assertEqual(refused.status_code, 409)
        self.client.force_login(self.manager)
        hidden = self.post(
            self.url(f"conversations/{conversation.id}/reply"), {"text": "Ответ"}
        )
        self.assertEqual(hidden.status_code, 404)

    def test_assignee_is_notified_about_new_message(self):
        TelegramLink.objects.create(user=self.owner, chat_id=10)
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        events.process_all()
        notice = OutboundMessage.objects.get(kind="message.received")
        self.assertEqual(notice.user, self.owner)

    def test_reached_call_answers_waiting_client(self):
        account, secret = self.telegram()
        self.hook(
            account,
            telegram_update(1),
            {"HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": secret},
        )
        lead = Conversation.objects.get(account=account).lead
        log_call(self.owner, self.org.id, lead.id, {"outcome": "no_answer"})
        self.assertIsNotNone(Lead.objects.get(pk=lead.pk).awaiting_reply_since)
        log_call(self.owner, self.org.id, lead.id, {"outcome": "reached"})
        self.assertIsNone(Lead.objects.get(pk=lead.pk).awaiting_reply_since)


class WhatsAppChannelTests(ChannelFixtures):
    def setUp(self):
        super().setUp()
        response = self.post(
            self.url("channels"),
            {
                "provider": "whatsapp_cloud",
                "phone_number_id": "1234567890",
                "access_token": "synthetic-access-token",
                "app_secret": "synthetic-app-secret",
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.verify_token = response.json()["verify_token"]
        self.account = ChannelAccount.objects.get()

    def payload(self, phone_number_id="1234567890", sent_at=None, wamid="wamid.1"):
        sent_at = sent_at or timezone.now()
        return {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "metadata": {"phone_number_id": phone_number_id},
                                "contacts": [
                                    {
                                        "wa_id": "77010000001",
                                        "profile": {"name": "Тестовый Отец"},
                                    }
                                ],
                                "messages": [
                                    {
                                        "from": "77010000001",
                                        "id": wamid,
                                        "timestamp": str(int(sent_at.timestamp())),
                                        "type": "text",
                                        "text": {"body": "Нужна помощь"},
                                    }
                                ],
                            },
                        }
                    ]
                }
            ],
        }

    def test_subscription_verification(self):
        url = f"/api/channels/{self.account.id}/webhook/"
        ok = self.site.get(
            url,
            {
                "hub.mode": "subscribe",
                "hub.verify_token": self.verify_token,
                "hub.challenge": "42",
            },
        )
        self.assertEqual((ok.status_code, ok.content), (200, b"42"))
        bad = self.site.get(
            url,
            {"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"},
        )
        self.assertEqual(bad.status_code, 403)
        listed = self.client.get(f"/api/{self.url('channels')}/").content.decode()
        self.assertNotIn(self.verify_token, listed)

    def test_signed_message_creates_lead_with_phone(self):
        self.assertEqual(self.signed(self.payload()).json(), {"accepted": 1})
        lead = Conversation.objects.get(account=self.account).lead
        self.assertEqual(
            (lead.client.phone, lead.client.name), ("+77010000001", "Тестовый Отец")
        )
        self.assertEqual(self.signed(self.payload(), secret="wrong").status_code, 403)
        other = self.signed(self.payload(phone_number_id="999", wamid="wamid.2"))
        self.assertEqual(other.json(), {"accepted": 0})

    def test_reply_window_and_delivery(self):
        self.signed(self.payload(sent_at=timezone.now() - timedelta(hours=25)))
        conversation = Conversation.objects.get(account=self.account)
        late = self.post(
            self.url(f"conversations/{conversation.id}/reply"), {"text": "Ответ"}
        )
        self.assertEqual(late.status_code, 409)
        self.signed(self.payload(wamid="wamid.fresh"))
        fresh = self.post(
            self.url(f"conversations/{conversation.id}/reply"), {"text": "Ответ"}
        )
        self.assertEqual(fresh.status_code, 201)
        graph = FakeGraph()
        worker.deliver_all(graph)
        self.assertEqual(graph.sent, [("1234567890", "77010000001", "Ответ")])
        self.assertEqual(
            Message.objects.get(direction="out").external_id, "wamid.reply"
        )

    def test_graph_errors(self):
        self.signed(self.payload())
        conversation = Conversation.objects.get(account=self.account)
        self.post(self.url(f"conversations/{conversation.id}/reply"), {"text": "Ответ"})
        worker.deliver_one(FakeGraph(error=GraphError(401, "graph_190")))
        self.assertEqual(ChannelDelivery.objects.get().status, "failed")

    def save_templates(self, templates):
        self.account.refresh_from_db()
        return self.post(
            self.url(f"channels/{self.account.id}"),
            {"version": self.account.version, "templates": templates},
        )

    def test_template_reply_after_window(self):
        template = {
            "name": "follow_up",
            "language": "ru",
            "text": "Здравствуйте, {{1}}! Удобно поговорить {{2}}?",
        }
        saved = self.save_templates([template])
        self.assertEqual(saved.json()["templates"], [template])
        broken = {**template, "text": "Пропущена {{2}}"}
        self.assertEqual(self.save_templates([broken]).status_code, 400)
        self.assertEqual(
            self.save_templates([{**template, "name": "Bad Name"}]).status_code, 400
        )
        self.signed(self.payload(sent_at=timezone.now() - timedelta(hours=25)))
        conversation = Conversation.objects.get(account=self.account)
        listed = self.client.get(
            f"/api/{self.url(f'leads/{conversation.lead_id}/conversations')}/"
        ).json()["items"][0]
        self.assertEqual(
            (listed["window_open"], listed["templates"]),
            (False, [{**template, "variables": 2}]),
        )
        self.assertIn("шаблоном", listed["closed_hint"])
        missing = self.reply(
            conversation, template={"name": "follow_up", "params": ["Тест"]}
        )
        self.assertEqual(missing.status_code, 400)
        sent = self.reply(
            conversation,
            template={"name": "follow_up", "params": ["Тестовый\nОтец", "сегодня"]},
        )
        self.assertEqual(sent.status_code, 201, sent.content)
        self.assertEqual(
            sent.json()["text"],
            "Здравствуйте, Тестовый Отец! Удобно поговорить сегодня?",
        )
        graph = FakeGraph()
        worker.deliver_all(graph)
        self.assertEqual(
            graph.templates,
            [
                (
                    "1234567890",
                    "77010000001",
                    "follow_up",
                    "ru",
                    ["Тестовый Отец", "сегодня"],
                )
            ],
        )
        self.assertEqual(
            Message.objects.get(direction="out").external_id, "wamid.template"
        )


class InstagramChannelTests(ChannelFixtures):
    def setUp(self):
        super().setUp()
        with patch("crm.channels.providers.InstagramApiClient", FakeInstagram):
            response = self.post(
                self.url("channels"),
                {
                    "provider": "instagram_login",
                    "access_token": "synthetic-instagram-token",
                    "app_secret": "synthetic-app-secret",
                },
            )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["name"], "@rehab_test")
        self.verify_token = response.json()["verify_token"]
        self.account = ChannelAccount.objects.get()

    def payload(self, mid="ig.1", echo=False, account=IG_ACCOUNT, sent_at=None):
        stamp = int((sent_at or timezone.now()).timestamp() * 1000)
        message = {"mid": mid, "text": "Здравствуйте, нужна консультация"}
        if echo:
            message["is_echo"] = True
        return {
            "object": "instagram",
            "entry": [
                {
                    "id": account,
                    "time": stamp,
                    "messaging": [
                        {
                            "sender": {"id": "igsid-1"},
                            "recipient": {"id": account},
                            "timestamp": stamp,
                            "message": message,
                        }
                    ],
                }
            ],
        }

    def test_message_creates_lead_and_skips_echo(self):
        self.assertEqual(self.signed(self.payload()).json(), {"accepted": 1})
        conversation = Conversation.objects.get(account=self.account)
        self.assertEqual(
            (conversation.source, conversation.lead.client.name),
            ("instagram", "Клиент из Instagram"),
        )
        echo = self.signed(self.payload(mid="ig.2", echo=True))
        self.assertEqual(echo.json(), {"accepted": 0})
        other = self.signed(self.payload(mid="ig.3", account="999"))
        self.assertEqual(other.json(), {"accepted": 0})
        self.assertEqual(self.signed(self.payload(), secret="wrong").status_code, 403)
        url = f"/api/channels/{self.account.id}/webhook/"
        ok = self.site.get(
            url,
            {
                "hub.mode": "subscribe",
                "hub.verify_token": self.verify_token,
                "hub.challenge": "7",
            },
        )
        self.assertEqual(ok.content, b"7")

    def test_reply_limits_window_and_delivery(self):
        self.signed(self.payload())
        conversation = Conversation.objects.get(account=self.account)
        self.assertEqual(self.reply(conversation, text="я" * 501).status_code, 400)
        self.assertEqual(
            self.reply(conversation, template={"name": "x"}).status_code, 400
        )
        self.assertEqual(self.reply(conversation, text="Перезвоним").status_code, 201)
        instagram = FakeInstagram()
        worker.deliver_all(instagram)
        self.assertEqual(instagram.sent, [("igsid-1", "Перезвоним")])
        self.assertEqual(Message.objects.get(direction="out").external_id, "ig.reply")
        Message.objects.filter(direction="in").update(
            sent_at=timezone.now() - timedelta(hours=25)
        )
        self.assertEqual(self.reply(conversation, text="Ответ").status_code, 409)

    def test_bad_token_and_templates_unsupported(self):
        rejected = FakeInstagram(error=GraphError(401, "graph_190"))
        with patch("crm.channels.providers.InstagramApiClient", lambda token: rejected):
            response = self.post(
                self.url("channels"),
                {
                    "provider": "instagram_login",
                    "access_token": "other-token",
                    "app_secret": "synthetic-app-secret",
                },
            )
        self.assertEqual(response.status_code, 400)
        templates = self.post(
            self.url(f"channels/{self.account.id}"),
            {"version": self.account.version, "templates": []},
        )
        self.assertEqual(templates.status_code, 400)


class ExtensionChatTests(ImportFixtures):
    def test_create_lead_from_chat_and_track_it(self):
        response = self.call(
            "inquiries",
            {
                "source": "whatsapp",
                "external_id": "77020000002@c.us",
                "title": "Тестовая Сестра",
                "caller_name": "Тестовая Сестра",
                "relationship": "Сестра",
                "phone": "+77020000002",
            },
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.json()["tracked"])
        conversation = Conversation.objects.get(external_id="77020000002@c.us")
        lead = conversation.lead
        self.assertEqual(
            (lead.source, lead.caller.relationship, lead.assignee),
            ("WhatsApp", "Сестра", self.owner_member),
        )
        again = self.call(
            "inquiries",
            {
                "source": "whatsapp",
                "external_id": "77020000002@c.us",
                "caller_name": "X",
            },
        )
        self.assertEqual(again.status_code, 409)

    def test_instagram_chat_without_phone(self):
        response = self.call(
            "inquiries",
            {
                "source": "instagram",
                "external_id": "ig-thread-1",
                "caller_name": "Тестовый Брат",
            },
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_imported_messages_update_reply_state(self):
        self.call("imports", self.payload([message("Ответьте", external_id="a1")]))
        self.lead_record.refresh_from_db()
        self.assertIsNotNone(self.lead_record.awaiting_reply_since)
        self.call(
            "imports",
            self.payload(
                [message("Отвечаю", direction="out", external_id="a2")],
                key=uuid.uuid4(),
            ),
        )
        self.lead_record.refresh_from_db()
        self.assertIsNone(self.lead_record.awaiting_reply_since)


@skipUnless(
    connection.vendor == "postgresql",
    "Конкурентные транзакции проверяются на PostgreSQL",
)
class ChannelConcurrencyTests(TransactionTestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(
            email="owner@channels.test", name="Владелец", password="Sales-River-5748!"
        )
        org = Organization.objects.create(name="Центр")
        branch = Branch.objects.create(organization=org, name="Основной")
        prepare_company(org)
        Membership.objects.create(user=owner, organization=org, role="owner")
        self.account = ChannelAccount.objects.create(
            organization=org,
            provider=ChannelAccount.Provider.TELEGRAM,
            name="@bot",
            external_id="bot",
            credentials=seal({"token": TOKEN}),
            branch=branch,
            created_by=owner,
        )

    def parallel(self, items):
        barrier = Barrier(2)

        def run(item):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return accept(self.account, item)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, items))

    def inbound(self, external_id):
        return Inbound(
            chat_id="5001",
            external_id=external_id,
            name="Клиент",
            phone="",
            text="Здравствуйте",
            sent_at=timezone.now(),
            has_attachment=False,
        )

    def test_first_messages_of_new_chat_open_one_lead(self):
        self.assertEqual(
            self.parallel([self.inbound("1"), self.inbound("2")]), [True, True]
        )
        self.assertEqual(Lead.objects.count(), 1)
        self.assertEqual(Message.objects.count(), 2)

    def test_same_message_twice_is_saved_once(self):
        results = self.parallel([self.inbound("1"), self.inbound("1")])
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(Message.objects.count(), 1)
