"""Diagnostic scenarios with in-memory providers. No external requests."""

from types import SimpleNamespace
from unittest.mock import patch

from crm.assistant import actions, knowledge, worker
from crm.assistant.models import AssistantRun, AssistantSettings, UsageAttempt
from crm.core.errors import ApiError
from crm.tests import test_auto_assistant as auto
from crm.tests import test_router as router
from crm.tests import test_waha as wa
from crm.tests.test_assistant import OLLAMA, FakeKit, ProviderError
from django.test import override_settings


class Edge(router.Routes):
    def test_route_change(self):
        self.start()
        self.enable(True)
        self.assertEqual(self.save(default="cloud").status_code, 200)
        job = self.reserve(quote=7)
        self.assertEqual(self.save(default="gpu").status_code, 200)
        auto.incoming(self.lead_record, "AFTER_SWITCH_MARKER")
        self.model.model = "other"
        worker.process_one(FakeKit(self.model))
        job.refresh_from_db()
        self.assertFalse(self.model.prompts)
        self.assertEqual(job.status, "failed")
        print(
            "SWITCH",
            job.pricing["profile"],
            job.status,
            any("AFTER_SWITCH_MARKER" in x for x in self.model.prompts),
        )

    def test_outage(self):
        self.start()
        self.model.usage = None
        self.model.error = ProviderError("connection", True)
        self.reserve()
        worker.process_one(FakeKit(self.model))
        self.enable(True)
        self.assertEqual(self.save(default="cloud").status_code, 200)
        other = self.reserve(quote=7)
        self.model.usage = (2000, 1000, 300)
        self.model.error = None
        self.model.model = "other"
        worker.process_one(FakeKit(self.model))
        other.refresh_from_db()
        self.assertEqual(other.status, "retry")
        print(
            "OUTAGE",
            list(UsageAttempt.objects.values_list("profile", "state")),
            other.status,
            other.last_error,
        )

    def test_legacy(self):
        with self.settings(CRM_AI=OLLAMA, AI_PROFILES="{}", AI_POLICY='{"stop":true}'):
            response = self.analyze()
            worker.process_one(FakeKit(self.model))
            self.assertFalse(self.model.prompts)
            print(
                "LEGACY",
                response.status_code,
                list(AssistantRun.objects.values_list("status", "pricing__paid")),
                len(self.model.prompts),
            )

    def test_prompt(self):
        run = SimpleNamespace(pricing={"limit": 1200})
        with self.assertRaises(ApiError):
            knowledge.bounded(
                run,
                "",
                {},
                "Клиент: Не подтверждаю, просто цитирую\n"
                + "x" * 2000
                + "\nЯ согласен на лечение.",
                {},
            )


class Flow(auto.Auto):
    def test_task_before_confirmation(self):
        lead = self.lead_record
        auto.incoming(lead, "Хочу узнать условия")
        worker.process_all(self.kit)
        lead.refresh_from_db()
        job = AssistantRun.objects.get()
        print(
            "AUTO",
            job.status,
            job.result.get("addiction"),
            lead.addiction,
            list(job.applied),
        )
        try:
            actions.apply(
                self.owner,
                self.org.pk,
                lead.pk,
                job.pk,
                dict(version=lead.version, fields=["addiction"]),
            )
        except ApiError as err:
            self.fail(str(err))
        lead.refresh_from_db()
        self.assertEqual(lead.addiction, "alcohol")
        self.assertEqual(lead.follow_up_tasks.count(), 1)


class Price(wa.WhatsAppTests):
    @override_settings(CRM_AI=OLLAMA)
    @patch.object(wa.Client, "session", return_value=wa.LIVE)
    def test_stale_price(self, session):
        self.event(body="Сколько стоит курс?")
        chat = wa.Conversation.objects.get()
        path = self.url(f"conversations/{chat.pk}/draft")
        cfg = AssistantSettings.objects.create(
            organization=self.org,
            consultant_enabled=True,
            features={"knowledge": True},
            knowledge=[
                dict(title="Цена", text="Стоимость курса 400000 тенге", branch_id="")
            ],
        )
        run = self.post(path, {"credits": 1}).json()["id"]
        worker.process_one(
            FakeKit(
                auto.FakeModel({"draft": "Курс стоит 400000 тенге", "handoff": False})
            )
        )
        cfg.refresh_from_db()
        cfg.knowledge = []
        cfg.version += 1
        cfg.save()
        response = self.client.get("/api/" + path + "/?run=" + run)
        self.assertEqual(response.status_code, 409)
