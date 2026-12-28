from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from crm.automation.defaults import create_default_scenarios
from crm.automation.engine import scan_scenarios
from crm.automation.models import Scenario, ScenarioRun
from crm.automation.params import DAY
from crm.events import worker
from crm.models import (
    Branch,
    FollowUpTask,
    Lead,
    LeadActivity,
    Membership,
    Organization,
    OutboundMessage,
    TelegramLink,
)
from crm.sales import pipeline
from crm.sales import services as sales
from crm.sales.calls import log_call
from crm.sales.setup import prepare_company
from crm.tests.test_notifications import CONFIGURED
from crm.tests.test_sales import SalesFixtures

User = get_user_model()


@override_settings(**CONFIGURED)
class ScenarioFixtures(SalesFixtures):
    def setUp(self):
        super().setUp()
        create_default_scenarios(self.org)
        TelegramLink.objects.create(user=self.owner, chat_id=1)
        TelegramLink.objects.create(user=self.manager, chat_id=2)

    def scenario(self, recipe):
        return Scenario.objects.get(organization=self.org, recipe=recipe)

    def messages(self, user=None):
        qs = OutboundMessage.objects.filter(kind="scenario")
        return qs.filter(user=user) if user else qs

    def move(self, lead, stage, **extra):
        lead.refresh_from_db()
        return sales.update_lead(
            self.owner,
            self.org.id,
            lead.id,
            {"version": lead.version, "stage": self.stage(stage), **extra},
        )


class EventScenarioTests(ScenarioFixtures):
    def test_new_lead_gets_call_task_once(self):
        lead = self.lead()
        worker.process_all()
        task = FollowUpTask.objects.get(lead=lead)
        self.assertEqual(
            (task.kind, task.title, task.created_by),
            ("call", "Позвонить по новой заявке", None),
        )
        self.assertAlmostEqual(
            task.due_at,
            lead.created_at + timedelta(minutes=15),
            delta=timedelta(seconds=5),
        )
        activity = LeadActivity.objects.get(lead=lead, kind="task")
        self.assertIsNone(activity.actor)
        self.assertIn("Сценарий «Позвонить по новой заявке»", activity.text)
        run = ScenarioRun.objects.get(lead=lead)
        self.assertEqual(run.summary, "Поставлена задача «Позвонить по новой заявке»")
        detail = self.client.get(f"/api/{self.url(f'leads/{lead.id}')}/").json()
        self.assertIn("Сценарий", [a["actor"] for a in detail["activities"]])

    def test_closing_and_reopening_cancels_only_obsolete_automatic_calls(self):
        lead = self.lead()
        worker.process_all()
        initial = FollowUpTask.objects.get(lead=lead)
        self.assertEqual(initial.scenario_run.lead_id, lead.id)
        manual = FollowUpTask.objects.create(
            lead=lead,
            kind="call",
            created_by=self.owner,
            title=initial.title,
            due_at=initial.due_at,
        )
        self.move(lead, "Связались")
        initial.refresh_from_db()
        self.assertIsNone(initial.cancelled_at)
        self.move(lead, "Отказ", refusal_reason="Дорого")
        worker.process_all()
        initial.refresh_from_db()
        self.assertIsNotNone(initial.cancelled_at)
        self.assertEqual(initial.version, 2)
        repeat = FollowUpTask.objects.get(lead=lead, call_stage_kind="refused")
        self.move(lead, "Связались")
        self.move(lead, "Поступил")
        worker.process_all()
        repeat.refresh_from_db()
        self.assertIsNotNone(repeat.cancelled_at)
        self.assertEqual(lead.follow_up_tasks.get(cancelled_at=None), manual)

    def test_delayed_events_do_not_revive_calls(self):
        lead = self.lead()
        self.move(lead, "Отказ", refusal_reason="Первый")
        self.move(lead, "Связались")
        self.move(lead, "Отказ", refusal_reason="Второй")
        worker.process_all()
        self.assertEqual(lead.follow_up_tasks.get().call_stage_kind, "refused")

    def test_completed_calls_remain_completed(self):
        lead = self.lead()
        worker.process_all()
        lead.follow_up_tasks.update(completed_at=timezone.now())
        self.move(lead, "Поступил")
        self.assertIsNone(lead.follow_up_tasks.get().cancelled_at)

    def test_disabled_scenario_does_nothing(self):
        Scenario.objects.filter(recipe="new_lead_call").update(enabled=False)
        self.lead()
        worker.process_all()
        self.assertFalse(FollowUpTask.objects.exists())

    def test_refusal_schedules_repeat_contact(self):
        lead = self.lead()
        self.move(lead, "Отказ", refusal_reason="Дорого")
        worker.process_all()
        task = FollowUpTask.objects.get(
            lead=lead, title="Связаться повторно после отказа"
        )
        self.assertAlmostEqual(
            task.due_at, timezone.now() + timedelta(days=30), delta=timedelta(minutes=1)
        )

    def test_stage_archive_moves_do_not_create_tasks(self):
        Scenario.objects.filter(recipe="new_lead_call").update(enabled=False)
        sales_lead = self.lead()
        sales.add_comment(self.owner, self.org.id, sales_lead.id, {"text": "x"})
        Scenario.objects.create(
            organization=self.org,
            recipe="stage_task",
            params={
                "stage": self.stage("Согласовали поступление"),
                "kind": "motivation",
                "title": "",
                "delay": DAY,
            },
        )
        pipeline.archive_stage(
            self.owner,
            self.org.id,
            self.stage("Новое"),
            {"move_to": self.stage("Согласовали поступление")},
        )
        worker.process_all()
        self.assertFalse(FollowUpTask.objects.exists())

    def test_admission_reminds_who_can_send(self):
        lead = self.lead()
        self.move(lead, "Поступил")
        worker.process_all()
        self.assertEqual(self.messages(self.owner).count(), 1)
        self.assertFalse(self.messages(self.manager).exists())
        self.assertEqual(
            ScenarioRun.objects.get(lead=lead, title__startswith="Поступил").summary,
            "Отправлено уведомлений: 1",
        )

    def test_other_company_scenarios_do_not_run(self):
        Scenario.objects.filter(organization=self.org).delete()
        create_default_scenarios(self.foreign)
        self.lead()
        worker.process_all()
        self.assertFalse(FollowUpTask.objects.exists())


class PeriodicScenarioTests(ScenarioFixtures):
    def backdate(self, lead, minutes):
        at = timezone.now() - timedelta(minutes=minutes)
        Lead.objects.filter(pk=lead.pk).update(created_at=at)
        LeadActivity.objects.filter(lead=lead).update(created_at=at)

    def test_unanswered_lead_alerts_assignee_and_leaders_once(self):
        Scenario.objects.exclude(recipe="response_sla").update(enabled=False)
        waiting, answered, ancient = self.lead(), self.lead(), self.lead()
        for lead in (waiting, answered):
            self.backdate(lead, 31)
        self.backdate(ancient, 8 * DAY)
        log_call(self.owner, self.org.id, answered.id, {"outcome": "reached"})
        self.assertEqual(scan_scenarios(), 1)
        self.assertEqual(self.messages(self.manager).count(), 1)
        self.assertEqual(self.messages(self.owner).count(), 1)
        self.assertNotIn(
            "Тестовый клиент",
            ScenarioRun.objects.get(lead=waiting).summary,
        )
        self.assertEqual(scan_scenarios(), 0)

    def test_forgotten_lead_reminds_until_planned(self):
        Scenario.objects.exclude(recipe="forgotten_lead").update(enabled=False)
        quiet, planned = self.lead(), self.lead()
        for lead in (quiet, planned):
            self.backdate(lead, 3 * DAY)
        Lead.objects.filter(pk=planned.pk).update(
            next_contact_at=timezone.now() + timedelta(hours=2)
        )
        self.assertEqual(scan_scenarios(), 1)
        self.assertEqual(ScenarioRun.objects.get().lead, quiet)
        self.assertEqual(scan_scenarios(), 0)


@override_settings(**CONFIGURED)
class ScenarioSettingsTests(SalesFixtures):
    def setUp(self):
        super().setUp()
        create_default_scenarios(self.org)

    def get(self):
        return self.client.get(f"/api/{self.url('scenarios')}/")

    def test_manager_cannot_manage_scenarios(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.get().status_code, 403)
        self.assertEqual(
            self.post(self.url("scenarios"), {"recipe": "stage_task"}).status_code, 403
        )

    def test_catalog_add_update_and_delete(self):
        data = self.get().json()
        self.assertEqual(len(data["items"]), 5)
        self.assertIn("forgotten_lead", [r["code"] for r in data["catalog"]])
        duplicate = self.post(self.url("scenarios"), {"recipe": "response_sla"})
        self.assertEqual(duplicate.status_code, 409)
        bad = self.post(
            self.url("scenarios"),
            {
                "recipe": "stage_task",
                "params": {
                    "stage": self.stage("Согласовали поступление"),
                    "kind": "other",
                },
            },
        )
        self.assertEqual(bad.status_code, 400)
        foreign = self.post(
            self.url("scenarios"),
            {
                "recipe": "stage_task",
                "params": {
                    "stage": self.stage("Согласовали поступление", self.foreign)
                },
            },
        )
        self.assertEqual(foreign.status_code, 400)
        created = self.post(
            self.url("scenarios"),
            {
                "recipe": "stage_task",
                "params": {
                    "stage": self.stage("Согласовали поступление"),
                    "kind": "visit",
                    "delay": 120,
                },
            },
        )
        self.assertEqual(created.status_code, 201, created.content)
        scenario = created.json()
        wrong = self.post(
            self.url(f"scenarios/{scenario['id']}"),
            {"version": scenario["version"], "params": {"delay": 7}},
        )
        self.assertEqual(wrong.status_code, 400)
        off = self.post(
            self.url(f"scenarios/{scenario['id']}"),
            {"version": scenario["version"], "enabled": False},
        )
        self.assertFalse(off.json()["enabled"])
        deleted = self.post(self.url(f"scenarios/{scenario['id']}/delete"), {})
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(len(self.get().json()["items"]), 5)

    def test_run_log_survives_deletion_and_respects_access(self):
        lead = self.lead()
        hidden = self.lead(assignee_id=str(self.owner_member.id))
        worker.process_all()
        Scenario.objects.filter(recipe="new_lead_call").delete()
        self.client.force_login(self.manager)
        runs = self.client.get(f"/api/{self.url(f'leads/{lead.id}/scenario-runs')}/")
        self.assertEqual(
            [r["title"] for r in runs.json()["items"]], ["Позвонить по новой заявке"]
        )
        forbidden = self.client.get(
            f"/api/{self.url(f'leads/{hidden.id}/scenario-runs')}/"
        )
        self.assertEqual(forbidden.status_code, 404)

    def test_archived_stage_is_reported(self):
        stage = self.stage("Отказ")
        pipeline.create_stage(
            self.owner, self.org.id, {"name": "Отказ 2", "kind": "refused"}
        )
        pipeline.archive_stage(self.owner, self.org.id, stage, {})
        items = self.get().json()["items"]
        refusal = next(i for i in items if i["recipe"] == "stage_task")
        self.assertEqual(refusal["problem"], "Этап в архиве — выберите другой.")


@skipUnless(
    connection.vendor == "postgresql",
    "Конкурентные транзакции проверяются на PostgreSQL",
)
class ScenarioConcurrencyTests(TransactionTestCase):
    def test_parallel_scans_run_scenario_once(self):
        owner = User.objects.create_user(
            email="owner@auto.test", name="Владелец", password="Sales-River-5748!"
        )
        org = Organization.objects.create(name="Центр")
        branch = Branch.objects.create(organization=org, name="Основной")
        prepare_company(org)
        member = Membership.objects.create(user=owner, organization=org, role="owner")
        create_default_scenarios(org)
        Scenario.objects.exclude(recipe="response_sla").update(enabled=False)
        client = sales.create_client(owner, org.id, {"name": "Клиент"})
        lead = sales.create_lead(
            owner,
            org.id,
            {
                "client_id": str(client.id),
                "assignee_id": str(member.id),
                "branch_id": str(branch.id),
                "title": "Заявка",
            },
        )
        Lead.objects.filter(pk=lead.pk).update(
            created_at=timezone.now() - timedelta(hours=1)
        )
        barrier = Barrier(2)

        def run(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return scan_scenarios()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertEqual(sorted(results), [0, 1])
        self.assertEqual(ScenarioRun.objects.count(), 1)
