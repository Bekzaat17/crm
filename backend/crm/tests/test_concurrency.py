from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless

from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase
from django.utils import timezone

from crm.core.errors import ApiError
from crm.core.throttle import throttle
from crm.core.tokens import digest
from crm.models import (
    AuditEvent,
    Invitation,
    Membership,
    Organization,
    RateLimitBucket,
    User,
)
from crm.organizations.services import accept_invitation
from crm.sales.setup import prepare_company


@skipUnless(
    connection.vendor == "postgresql",
    "Конкурентные транзакции проверяются на PostgreSQL",
)
class ConcurrencyTests(TransactionTestCase):
    def test_parallel_acceptance_creates_exactly_one_membership(self):
        self._accept_twice(False)

    def test_parallel_owner_replacement(self):
        self._accept_twice(True)

    def _accept_twice(self, replacing):
        user = User.objects.create_user(
            email="worker@example.test", name="Сотрудник", password="Forest-River-2748!"
        )
        owner = User.objects.create_user(
            email="owner@example.test", name="Владелец", password="Forest-River-2748!"
        )
        organization = Organization.objects.create(name="Центр")
        if replacing:
            owner.is_superuser = True
            owner.save(update_fields=["is_superuser"])
            original = Membership.objects.create(
                user=owner, organization=organization, role="owner"
            )
        token = "synthetic-concurrent-invitation-token"
        Invitation.objects.create(
            organization=organization,
            email=user.email,
            role="owner" if replacing else "manager",
            replaces_owner_id=original.pk if replacing else None,
            invited_by=owner,
            token_hash=digest(token),
            expires_at=timezone.now() + timedelta(days=1),
        )
        barrier = Barrier(2)

        def accept():
            close_old_connections()
            try:
                actor = User.objects.get(pk=user.pk)
                barrier.wait(timeout=10)
                try:
                    accept_invitation(token, actor, {})
                    return "accepted"
                except ApiError:
                    return "closed"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: accept(), range(2)))
        self.assertCountEqual(results, ["accepted", "closed"])
        self.assertEqual(Membership.objects.count(), 2 if replacing else 1)
        if replacing:
            self.assertEqual(Membership.objects.get(role="owner").user_id, user.pk)
        self.assertEqual(
            AuditEvent.objects.filter(action="invitation.accepted").count(), 1
        )

    def test_shared_throttle_does_not_lose_parallel_increments(self):
        barrier = Barrier(6)

        def increment():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                throttle("concurrent-test", "synthetic", 10)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda _: increment(), range(6)))
        self.assertEqual(RateLimitBucket.objects.get().count, 6)

    def test_parallel_lead_edits_detect_stale_version(self):
        from crm.models import Branch, Client
        from crm.sales import services as sales

        actor = User.objects.create_user(
            email="sales-concurrent@example.test",
            name="Владелец",
            password="Forest-River-2748!",
        )
        org = Organization.objects.create(name="Центр")
        prepare_company(org)
        membership = Membership.objects.create(
            user=actor, organization=org, role="owner"
        )
        branch = Branch.objects.create(organization=org, name="Основной")
        client = Client.objects.create(
            organization=org, created_by=actor, name="Клиент"
        )
        lead = sales.create_lead(
            actor,
            org.id,
            dict(
                client_id=str(client.id),
                assignee_id=str(membership.id),
                branch_id=str(branch.id),
                title="Консультация",
            ),
        )
        barrier = Barrier(2)

        def update(stage):
            close_old_connections()
            try:
                user = User.objects.get(pk=actor.pk)
                barrier.wait(timeout=10)
                try:
                    sales.update_lead(
                        user, org.id, lead.id, {"version": 1, "stage": stage}
                    )
                    return "updated"
                except ApiError as error:
                    return error.status
            finally:
                connections.close_all()

        stages = [
            str(org.pipeline_stages.get(name=name).id)
            for name in ("Согласовали поступление", "Связались")
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(update, stages))
        self.assertCountEqual(results, ["updated", 409])
        lead.refresh_from_db()
        self.assertEqual(lead.version, 2)

    def test_parallel_workers_cannot_claim_same_transfer(self):
        from crm.models import AdmissionTransfer, Branch, Client, Lead, RehubCenter

        owner = User.objects.create_user(
            email="outbox@example.test", name="Владелец", password="Forest-River-2748!"
        )
        org = Organization.objects.create(name="Центр")
        member = Membership.objects.create(user=owner, organization=org, role="owner")
        branch = Branch.objects.create(organization=org, name="Основной")
        prepare_company(org)
        client = Client.objects.create(
            organization=org, created_by=owner, name="Тестовый клиент"
        )
        lead = Lead.objects.create(
            organization=org,
            client=client,
            assignee=member,
            branch=branch,
            title="Поступление",
            stage=org.pipeline_stages.get(name="Новое"),
        )
        center = RehubCenter.objects.create(
            organization=org,
            name="Центр",
            domain="test.rehubpro.kz",
            verified_at=timezone.now(),
        )
        job = AdmissionTransfer.objects.create(
            lead=lead, center=center, payload={}, confirmed_by=owner
        )
        barrier = Barrier(2)

        def claim(_):
            from crm.integrations.delivery import claim_next

            close_old_connections()
            try:
                barrier.wait(timeout=10)
                result = claim_next()
                return str(result.id) if result else None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, range(2)))
        self.assertCountEqual(results, [str(job.id), None])
        job.refresh_from_db()
        self.assertEqual(job.attempt_count, 1)

    def test_last_ai_credit(self):
        from crm.assistant import credits, services
        from crm.models import AssistantSettings, Branch, Client, Lead

        org = Organization.objects.create(name="Проверка бюджета")
        prepare_company(org)
        AssistantSettings.objects.create(
            organization=org, enabled=True, company_limit=1
        )
        branch = Branch.objects.create(organization=org, name="Филиал")
        jobs = []
        for i in range(2):
            actor = User.objects.create_user(
                email=f"test{i}@credit.test", name="Тест", password="Sales-River-5748!"
            )
            member = Membership.objects.create(
                organization=org, user=actor, role="manager"
            )
            client = Client.objects.create(
                organization=org, created_by=actor, name="Тестовый клиент"
            )
            lead = Lead.objects.create(
                organization=org,
                client=client,
                assignee=member,
                stage=org.pipeline_stages.first(),
                branch=branch,
                title="Тест",
            )
            jobs.append((actor, lead))
        barrier = Barrier(2)

        def request(pair):
            actor, lead = pair
            try:
                barrier.wait(timeout=10)
                services.request_analysis(actor, org.pk, lead.pk)
                return 201
            except ApiError as exc:
                return exc.status
            finally:
                connections.close_all()

        with (
            self.settings(CRM_AI={"provider": "ollama", "model": "test"}),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            self.assertCountEqual(list(pool.map(request, jobs)), [201, 409])
        self.assertEqual(credits.snapshot(org.pk, actor.pk)["balance"], 99)
