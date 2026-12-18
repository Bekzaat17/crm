from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from crm.assistant import credits, services, worker
from crm.assistant.models import AssistantRun, AssistantSettings, CreditEntry
from crm.assistant.providers import ProviderError
from crm.core.errors import ApiError
from crm.models import Conversation, ExtensionToken, FollowUpTask, Message
from crm.tests.test_assistant import OLLAMA, AssistantFixtures, FakeKit, FakeModel
from crm.tests.test_conversations import ImportFixtures, message


@override_settings(CRM_AI=OLLAMA)
class BudgetTests(AssistantFixtures):
    def setUp(self):
        super().setUp()
        self.enable()

    def state(self):
        return credits.snapshot(self.org.pk, self.owner.pk)

    def test_retry_and_refund(self):
        self.analyze()
        self.analyze()
        self.assertEqual(self.state()["balance"], 99)
        worker.process_one(FakeKit(FakeModel(error=ProviderError("connection", True))))
        self.assertEqual(self.state()["balance"], 99)
        AssistantRun.objects.update(next_attempt_at=timezone.now())
        with patch(
            "crm.assistant.credits.month",
            return_value=credits.month() + timedelta(days=32),
        ):
            worker.process_one(
                FakeKit(FakeModel(error=ProviderError("refused", False)))
            )
            self.assertEqual(self.state()["used"]["company"], 0)
        self.assertEqual(self.state()["balance"], 100)
        self.assertEqual(self.state()["used"]["manager"], 0)
        self.assertEqual(CreditEntry.objects.filter(kind="return").count(), 1)

    def test_limits(self):
        for key in ["company_limit", "employee_limit", "manager_limit"]:
            AssistantSettings.objects.update(**{key: 0})
            self.assertEqual(self.analyze().status_code, 409)
            AssistantSettings.objects.update(**{key: 1})
        self.assertFalse(AssistantRun.objects.exists())
        self.analyze()
        worker.process_one(FakeKit())
        self.assertEqual(self.state()["used"]["employee"], 1)
        self.assertEqual(self.analyze().status_code, 409)
        with patch(
            "crm.assistant.credits.month",
            return_value=credits.month() + timedelta(days=32),
        ):
            self.assertEqual(self.analyze().status_code, 201)
        self.assertEqual(self.state()["balance"], 98)
        self.assertEqual(
            credits.snapshot(self.foreign.pk, self.owner.pk)["balance"], 100
        )

    def test_payment_and_access(self):
        self.assertTrue(credits.fund(self.org.pk, 1000, "synthetic"))
        self.assertFalse(credits.fund(self.org.pk, 1000, "synthetic"))
        with self.assertRaises(ApiError):
            credits.fund(self.org.pk, 3000, "synthetic")
        self.assertEqual(self.state()["balance"], 1100)
        path = "/api/" + self.url("assistant") + "/?history=1"
        self.assertEqual(len(self.client.get(path).json()["budget"]["history"]), 2)
        self.client.force_login(self.manager)
        self.assertNotIn("history", self.client.get(path).json()["budget"])
        self.assertEqual(
            self.post(
                self.url("assistant"), {"version": 1, "company_limit": 900}
            ).status_code,
            403,
        )

    def test_permitted_fields_task_and_undo(self):
        lead = self.lead_record
        self.analyze()
        worker.process_one(FakeKit())
        job = AssistantRun.objects.get()
        path = self.url(f"leads/{lead.pk}/assistant/{job.pk}/apply")
        self.assertEqual(
            self.post(path, dict(version=1, fields=["contact_target"])).status_code, 400
        )
        cmd = dict(
            version=1,
            fields=["urgent", "readiness"],
            task=dict(title="Обсудить план", due_at=timezone.now().isoformat()),
        )
        result = self.post(path, cmd)
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(self.post(path, cmd).status_code, 409)
        lead.refresh_from_db()
        self.assertTrue(lead.urgent)
        self.assertEqual(FollowUpTask.objects.count(), 1)
        self.assertEqual(self.post(path, dict(version=2, undo=True)).status_code, 200)
        lead.refresh_from_db()
        self.assertFalse(lead.urgent)
        self.assertIsNotNone(FollowUpTask.objects.get().cancelled_at)
        self.assertEqual(self.state()["balance"], 99)

    def test_worker_rechecks_access(self):
        services.request_analysis(self.manager, self.org.pk, self.lead_record.pk)
        self.lead_record.assignee = self.owner_member
        self.lead_record.save()
        kit = FakeKit()
        worker.process_one(kit)
        self.assertEqual(kit.model.prompts, [])
        self.assertEqual(self.state()["balance"], 100)


@override_settings(CRM_AI=OLLAMA)
class ChatTests(ImportFixtures):
    def test_consultant_only(self):
        ExtensionToken.objects.update(workspace=True)
        AssistantSettings.objects.create(organization=self.org, consultant_enabled=True)
        for chat in ("alpha", "other"):
            self.call("imports", self.payload([message(chat)], external_id=chat))
        data = dict(
            lead_id=str(self.lead_record.pk),
            source="whatsapp",
            external_id="alpha",
            version=1,
        )
        self.assertEqual(
            self.call("workspace", {**data, "action": "analysis"}).status_code, 409
        )
        response = self.call("workspace", {**data, "action": "draft"})
        self.assertEqual(response.status_code, 200, response.content)
        kit = FakeKit(
            FakeModel(dict(draft="В какое время удобно поговорить?", handoff=False))
        )
        worker.process_one(kit)
        self.assertIn("alpha", kit.model.prompts[0])
        self.assertNotIn("other", kit.model.prompts[0])
        self.assertEqual(
            self.call("workspace", data).json()["assistant"]["draft"]["run"]["result"][
                "draft"
            ],
            "В какое время удобно поговорить?",
        )
        self.assertIsNone(
            self.call("workspace", {**data, "external_id": "other"}).json()[
                "assistant"
            ]["draft"]["run"]
        )
        self.assertFalse(Message.objects.filter(direction="out").exists())
        self.assertEqual(
            credits.snapshot(self.org.pk, self.owner.pk)["used"]["consultant"], 1
        )
        self.lead_record.contact_target = "none"
        self.lead_record.save()
        self.assertEqual(
            self.call("workspace", {**data, "action": "draft"}).status_code, 409
        )

    def test_disconnect_returns_credit(self):
        ExtensionToken.objects.update(workspace=True)
        AssistantSettings.objects.create(organization=self.org, enabled=True)
        self.call("imports", self.payload([message("hello")]))
        data = dict(
            lead_id=str(self.lead_record.pk),
            source="whatsapp",
            external_id="chat-1",
            version=1,
            action="analysis",
        )
        self.assertEqual(self.call("workspace", data).status_code, 200)
        Conversation.objects.update(tracking=False)
        worker.process_one(FakeKit())
        self.assertEqual(credits.snapshot(self.org.pk, self.owner.pk)["balance"], 100)
