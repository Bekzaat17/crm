from uuid import uuid4

from django.test import override_settings
from django.utils import timezone

from crm.assistant import actions, knowledge, worker
from crm.assistant.models import AssistantRun, AssistantSettings, ReviewRequest
from crm.conversations.models import Conversation
from crm.core.errors import ApiError
from crm.tests.test_assistant import (
    ANSWER,
    OLLAMA,
    AssistantFixtures,
    FakeKit,
    FakeModel,
)


def incoming(lead, text="Алкогольная зависимость"):
    from crm.assistant.automatic import schedule

    lead.message_received(timezone.now())
    lead.save()
    chat, _ = Conversation.objects.get_or_create(
        organization=lead.organization,
        lead=lead,
        source="whatsapp",
        external_id=f"{lead.pk}@c.us",
        defaults=dict(title="Test", tracking=True),
    )
    chat.messages.create(
        sent_at=timezone.now(), text=text, direction="in", fingerprint=str(uuid4())
    )
    schedule(lead, chat)
    ReviewRequest.objects.filter(lead=lead).update(due=timezone.now())


@override_settings(CRM_AI=OLLAMA)
class Auto(AssistantFixtures):
    def setUp(self):
        super().setUp()
        self.enable()
        self.lead_record.caller = None
        self.cfg = AssistantSettings.objects.get(organization=self.org)
        self.cfg.features = dict(
            background=True, autofill=True, autotask=True, knowledge=True
        )
        self.cfg.feature_limits = {"background": 1}
        self.cfg.save()
        self.model = FakeModel(dict(ANSWER, urgent=False, addiction="alcohol"))
        self.kit = FakeKit(self.model)

    def test_batch_and_undo(self):
        lead = self.lead_record
        incoming(lead, "Хочу узнать условия")
        incoming(lead)
        self.assertEqual(ReviewRequest.objects.count(), 1)
        worker.process_all(self.kit)
        lead.refresh_from_db()
        run = AssistantRun.objects.get()
        self.assertEqual(lead.addiction, "alcohol", run.last_error)
        self.assertEqual(lead.follow_up_tasks.count(), 1)
        self.assertEqual(len(self.model.prompts), 1)
        actions.apply(
            self.owner,
            self.org.pk,
            lead.pk,
            run.pk,
            dict(version=lead.version, undo=True),
        )
        lead.refresh_from_db()
        self.assertFalse(lead.addiction)
        self.assertTrue(lead.follow_up_tasks.get().cancelled_at)

    def test_rag(self):
        self.cfg.knowledge = [
            dict(title="Цена", text="Тариф общий", branch_id=""),
            dict(title="Цена", text="Тариф местный", branch_id=str(self.branch.pk)),
            dict(title="Стоимость", text="Чужой", branch_id=str(uuid4())),
        ]
        self.cfg.save()
        incoming(self.lead_record, "Бағасы қанша?")
        worker.process_all(self.kit)
        prompt = self.model.prompts[0]
        self.assertIn("Тариф местный", prompt)
        self.assertNotIn("общий", prompt)
        self.assertNotIn("Чужой", prompt)
        self.assertEqual(
            AssistantRun.objects.get().result["sources"], ["Цена (филиал)"]
        )
        self.assertFalse(AssistantRun.objects.get().lead.addiction)
        with self.assertRaises(ApiError):
            knowledge.validate(self.foreign.pk, [self.cfg.knowledge[1]])

    def test_disabled(self):
        incoming(self.lead_record)
        self.cfg.enabled = False
        self.cfg.save()
        worker.process_all(self.kit)
        self.assertFalse(AssistantRun.objects.exists())
        self.assertFalse(self.model.prompts)

    def test_changed_during_generation(self):
        incoming(self.lead_record)

        def answer(*args):
            self.cfg.version += 1
            self.cfg.save()
            return self.model.answer

        self.model.complete_json = answer
        worker.process_all(self.kit)
        run = AssistantRun.objects.get()
        self.assertFalse(run.applied)
        self.assertFalse(run.lead.follow_up_tasks.exists())
        self.assertFalse(run.result.get("summary"))

    def test_advice_only(self):
        self.cfg.features = {"background": True}
        self.cfg.save()
        incoming(self.lead_record)
        worker.process_all(self.kit)
        run = AssistantRun.objects.get()
        self.assertTrue(run.result["next_step"])
        self.assertFalse(run.applied)
        self.assertFalse(run.lead.addiction)
        self.assertFalse(run.lead.follow_up_tasks.exists())

    def test_skip_greeting_and_no_contact(self):
        incoming(self.lead_record, "Сәлем!")
        self.lead_record.contact_target = "none"
        incoming(self.lead_record)
        self.assertFalse(ReviewRequest.objects.exists())

    def test_one_task_and_do_not_overwrite(self):
        from datetime import timedelta

        from crm.work.services import create_task

        lead = self.lead_record
        lead.addiction = "mixed"
        incoming(lead)
        create_task(
            self.owner,
            self.org.pk,
            lead.pk,
            dict(
                kind="other",
                title="Проверить",
                due_at=(timezone.now() + timedelta(hours=1)).isoformat(),
            ),
        )
        worker.process_all(self.kit)
        lead.refresh_from_db()
        self.assertEqual(lead.addiction, "mixed")
        self.assertEqual(lead.follow_up_tasks.count(), 1)
        self.assertFalse(AssistantRun.objects.get().applied)

    def test_no_call_after_settings_change(self):
        from crm.assistant.automatic import dispatch
        from crm.assistant.services import update_settings

        incoming(self.lead_record)
        dispatch()
        update_settings(
            self.owner,
            self.org.pk,
            dict(version=self.cfg.version, features=dict(background=False)),
        )
        worker.process_all(self.kit)
        self.assertFalse(self.model.prompts)
        self.assertEqual(
            AssistantRun.objects.get().entries.get(kind="return").amount, 1
        )

    def test_recent_message_survives_long_history(self):
        from types import SimpleNamespace

        body, sources = knowledge.bounded(
            SimpleNamespace(pricing={"limit": 1800}),
            "system",
            {},
            "старая история\n" * 200 + "Клиент: Цена?",
            {"Цена": "Условия"},
        )
        self.assertIn("Клиент: Цена?", body)
        self.assertEqual(sources, ["Цена"])
        self.assertLess(len(body.encode()), 776)

    def test_knowledge_access(self):
        path = "/api/" + self.url("assistant") + "/?history=1"
        material = dict(
            title="Стоимость", text="Условия", branch_id=str(self.branch.pk)
        )
        self.assertEqual(
            self.post(
                self.url("assistant"),
                dict(version=self.cfg.version, knowledge=[material]),
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get(path).json()["knowledge"], [material])
        self.client.force_login(self.manager)
        self.assertNotIn("knowledge", self.client.get(path).json())
        self.assertEqual(
            self.post(
                self.url("assistant"), dict(version=self.cfg.version + 1, knowledge=[])
            ).status_code,
            403,
        )

    def test_callers_and_questions_require_review(self):
        self.lead_record.caller = self.mother
        incoming(self.lead_record, "У меня алкогольная зависимость")
        worker.process_all(self.kit)
        self.lead_record.refresh_from_db()
        self.assertFalse(self.lead_record.addiction)

    def test_require_background_limit(self):
        from crm.assistant.services import update_settings

        with self.assertRaises(ApiError):
            update_settings(
                self.owner,
                self.org.pk,
                dict(version=self.cfg.version, feature_limits={"background": 0}),
            )
        self.cfg.refresh_from_db()
        self.assertEqual(self.cfg.feature_limits["background"], 1)

    def test_skip_after_response(self):
        incoming(self.lead_record)
        self.lead_record.replied(timezone.now())
        self.lead_record.save()
        worker.process_all(self.kit)
        self.assertFalse(AssistantRun.objects.exists())
        self.assertFalse(self.model.prompts)

    def test_cooldown_and_no_duplicate_task(self):
        from datetime import timedelta

        self.cfg.feature_limits = {"background": 2}
        self.cfg.save()
        incoming(self.lead_record)
        worker.process_all(self.kit)
        self.lead_record.refresh_from_db()
        incoming(self.lead_record, "А условия?")
        worker.process_all(self.kit)
        self.assertEqual(len(self.model.prompts), 1)
        self.assertGreater(
            ReviewRequest.objects.get().due, timezone.now() + timedelta(minutes=14)
        )
        AssistantRun.objects.update(created_at=timezone.now() - timedelta(minutes=16))
        ReviewRequest.objects.update(due=timezone.now())
        worker.process_all(self.kit)
        self.assertEqual(len(self.model.prompts), 2)
        self.assertEqual(self.lead_record.follow_up_tasks.count(), 1)

    def test_bilingual_documents_and_no_price_for_center(self):
        self.cfg.knowledge = [
            dict(title="Документы", text="Условия приёма", branch_id=""),
            dict(title="Цена", text="Тариф", branch_id=""),
        ]
        self.cfg.save()
        incoming(self.lead_record, "Какие нужны в центр құжаттар?")
        worker.process_all(self.kit)
        self.assertEqual(
            AssistantRun.objects.get().result["sources"], ["Документы (компания)"]
        )
