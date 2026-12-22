"""Параллельные исполнители на изолированной тестовой БД PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor

from crm.assistant import worker
from crm.assistant.models import AssistantRun, AssistantSettings, ReviewRequest
from crm.models import Branch, Membership, Organization, User
from crm.sales.models import Client, Lead, PipelineStage
from crm.sales.setup import prepare_company
from crm.tests.test_assistant import ANSWER, OLLAMA, FakeKit, FakeModel
from crm.tests.test_auto_assistant import incoming
from django.db import connection, connections
from django.test import TransactionTestCase, override_settings


@override_settings(CRM_AI=OLLAMA)
class AssistantScale(TransactionTestCase):
    def test_companies(self):
        if connection.vendor != "postgresql":
            self.skipTest("Нужны блокировки PostgreSQL")
        user = User.objects.create_user(email="synthetic@local.test", name="QA")
        for i in range(100):
            org = Organization.objects.create(name=f"org{i}")
            prepare_company(org)
            member = Membership.objects.create(
                user=user, organization=org, role="owner"
            )
            branch = Branch.objects.create(name="b", organization=org)
            lead = Lead.objects.create(
                organization=org,
                branch=branch,
                assignee=member,
                title="test",
                stage=PipelineStage.objects.filter(
                    organization=org, kind="open"
                ).first(),
                client=Client.objects.create(
                    organization=org, created_by=user, name="Тест"
                ),
            )
            AssistantSettings.objects.create(
                organization=org,
                enabled=True,
                features=dict(background=True, autotask=True, knowledge=True),
                feature_limits=dict(background=1),
                knowledge=[
                    dict(title="Цена " + org.name, text="Материал", branch_id="")
                ],
            )
            incoming(lead, "Цена")
            incoming(lead, "Цена?")

        def work(_):
            try:
                return worker.process_all(
                    FakeKit(FakeModel(dict(ANSWER, urgent=False))), limit=150
                )
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(work, range(6)))
        self.assertFalse(ReviewRequest.objects.exists())
        self.assertEqual(AssistantRun.objects.count(), 100)
        self.assertEqual(
            AssistantRun.objects.values("organization").distinct().order_by().count(),
            100,
        )
        for r in AssistantRun.objects.select_related("organization", "lead"):
            self.assertEqual(r.status, "done", r.last_error)
            self.assertEqual(
                r.result["sources"], ["Цена " + r.organization.name + " (компания)"]
            )
            self.assertEqual(r.entries.get(kind="hold").amount, -1)
            self.assertEqual(r.lead.follow_up_tasks.count(), 1)
