from unittest.mock import Mock

from django.utils import timezone

from crm.intake.selectors import inbox
from crm.tests.test_conversations import ImportFixtures, message
from crm.tests.test_delivery import (
    ApiError,
    DeliveryFixtures,
    Reply,
    delivery,
    services,
)
from crm.work.selectors import filtered_tasks


class Chat(ImportFixtures):
    def test_archive(self):
        lead = self.lead_record
        self.assertEqual(
            self.call(
                "imports",
                self.payload([message("hello", direction="out", external_id="1")]),
            ).status_code,
            201,
        )
        self.assertEqual(
            self.post(
                self.url(f"leads/{lead.pk}"),
                dict(version=1, stage=self.stage("Отказ"), refusal_reason="test"),
            ).status_code,
            200,
        )
        self.assertEqual(
            self.call(
                "imports", self.payload([message("new", external_id="2")])
            ).status_code,
            201,
        )
        lead.refresh_from_db()
        self.assertIsNotNone(lead.awaiting_reply_since)
        self.assertTrue(inbox(self.member).exists())
        item = self.client.get("/api/" + self.url("inbox") + "/").json()["items"][0]
        path = self.url(f"inbox/{lead.pk}/repeat")
        data = dict(version=lead.version, chat_id=item["repeat_chats"][0]["id"])
        result = self.post(path, data)
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(self.post(path, data).status_code, 409)
        lead.refresh_from_db()
        self.assertEqual(lead.stage.kind, "refused")
        new = inbox(self.member).get()
        self.assertEqual(new.client_id, lead.client_id)
        self.assertEqual(new.conversations.get().messages.count(), 2)

    def test_contact(self):
        lead = self.lead_record
        self.assertEqual(
            self.post(
                self.url(f"leads/{lead.pk}"), dict(version=1, contact_target="none")
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                self.url(f"leads/{lead.pk}/tasks"),
                dict(kind="call", due_at=timezone.now().isoformat()),
            ).status_code,
            409,
        )
        self.assertFalse(filtered_tasks(self.member, "overdue", "call").exists())

    def test_history_and_identical_rows_across_chunks(self):
        first = self.payload([message("one", occurrence=1)])
        self.assertEqual(
            self.call("imports", dict(first, history_only=True)).status_code, 201
        )
        self.lead_record.refresh_from_db()
        self.assertIsNone(self.lead_record.awaiting_reply_since)
        last = self.payload([message("one", occurrence=2)])
        self.assertEqual(self.call("imports", last).json()["created"], 1)
        self.assertEqual(
            self.call("imports", self.payload(last["messages"])).json()["created"], 0
        )
        self.lead_record.refresh_from_db()
        self.assertIsNotNone(self.lead_record.awaiting_reply_since)

    def test_change_restore(self):
        lead = self.lead_record
        path = self.url(f"leads/{lead.pk}/tasks")
        due = timezone.now().isoformat()
        call = self.post(path, dict(kind="call", due_at=due)).json()
        task = self.post(path, dict(kind="visit", location="Test", due_at=due)).json()
        url = self.url("tasks/" + call["id"])
        self.assertEqual(
            self.post(url, dict(cancelled=True, version=1)).status_code, 200
        )
        self.post(self.url(f"leads/{lead.pk}"), dict(version=1, contact_target="none"))
        self.assertEqual(
            self.post(url, dict(cancelled=False, version=2)).status_code, 409
        )
        self.assertEqual(
            self.post(
                self.url("tasks/" + task["id"]), dict(kind="call", version=1)
            ).status_code,
            409,
        )


class Transfer(DeliveryFixtures):
    def test_cancel(self):
        job = self.queued()
        self.assertEqual(
            self.post(
                self.url(f"leads/{self.lead_record.pk}"),
                dict(version=1, stage=self.stage("Отказ"), refusal_reason="test"),
            ).status_code,
            200,
        )
        transport = Mock()
        transport.request.return_value = Reply(
            409, {"error": "Справочник зависимостей изменился."}
        )
        delivery.deliver_one(transport)
        transport.request.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, "cancelled")
        with self.assertRaises(ApiError):
            services.retry_admission(self.owner, self.org.id, job.pk)

    def test_repair(self):
        self.center.dependency_catalog = [dict(code="old")]
        self.center.save()
        job, _ = services.queue_admission(
            self.owner,
            self.org.id,
            self.lead_record.pk,
            dict(self.data(), dependency_codes=["old"]),
        )
        transport = Mock()
        transport.request.return_value = Reply(
            409, {"error": "Справочник зависимостей изменился."}
        )
        delivery.deliver_one(transport)
        self.center.dependency_catalog = []
        self.center.save()
        with self.assertRaises(ApiError):
            self.queued()
        replacement, _ = services.queue_admission(
            self.owner,
            self.org.id,
            self.lead_record.pk,
            dict(self.data(), replace_id=str(job.pk)),
        )
        self.assertNotEqual(job.pk, replacement.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, "replaced")
        self.assertEqual(job.payload["admission"]["dependency_codes"], ["old"])

    def test_unknown(self):
        job = self.queued()
        transport = Mock()
        transport.request.side_effect = TimeoutError
        delivery.deliver_one(transport)
        with self.assertRaises(ApiError):
            services.queue_admission(
                self.owner,
                self.org.id,
                self.lead_record.pk,
                dict(self.data(), replace_id=str(job.pk)),
            )
