import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.core.exceptions import ImproperlyConfigured
from django.db import close_old_connections, connection, connections, transaction
from django.test import TransactionTestCase, override_settings

from crm.events import worker
from crm.events.bus import publish
from crm.events.registry import Registry, registry
from crm.events.types import EventType
from crm.models import (
    AuditEvent,
    DomainEvent,
    EventDelivery,
    Organization,
    OutboundMessage,
    PipelineStage,
    TelegramLink,
)
from crm.sales import pipeline, services
from crm.tests.test_notifications import CONFIGURED
from crm.tests.test_sales import SalesFixtures

ASSIGNED = "notifications.lead_assigned"


def events(event_type):
    return DomainEvent.objects.filter(type=event_type).order_by("id")


@override_settings(**CONFIGURED)
class DomainEventTests(SalesFixtures):
    def setUp(self):
        super().setUp()
        TelegramLink.objects.create(user=self.manager, chat_id=1001)

    def subscribe(self, name, handler, *types):
        registry.register(name, types or [EventType.LEAD_CREATED], handler)
        self.addCleanup(registry.unregister, name)

    def assigned_messages(self):
        return OutboundMessage.objects.filter(kind="lead.assigned")

    def test_created_lead_publishes_event_and_notifies_assignee_once(self):
        lead = self.lead()
        event = events(EventType.LEAD_CREATED).get()
        self.assertEqual(
            (event.organization_id, event.subject_id, event.actor_id),
            (self.org.id, lead.id, self.owner.id),
        )
        self.assertEqual(event.data["assignee_id"], str(self.member.id))
        self.assertEqual(event.data["stage_kind"], PipelineStage.Kind.OPEN)
        self.assertEqual(
            sorted(event.deliveries.values_list("subscriber", flat=True)),
            ["automation.scenarios", ASSIGNED],
        )
        worker.process_all()
        message = self.assigned_messages().get()
        self.assertEqual(
            (message.user, message.channel, message.url),
            (self.manager, "telegram", f"/c/{self.org.id}/leads/{lead.id}"),
        )
        self.assertEqual(
            set(event.deliveries.values_list("status", flat=True)),
            {EventDelivery.Status.DONE},
        )
        self.assertEqual(worker.process_all(), 0)
        self.assertEqual(self.assigned_messages().count(), 1)

    def test_self_assigned_lead_does_not_notify(self):
        own_client = services.create_client(
            self.manager, self.org.id, {"name": "Клиент менеджера"}
        )
        services.create_lead(
            self.manager,
            self.org.id,
            dict(
                client_id=str(own_client.id),
                branch_id=str(self.branch.id),
                title="Своё обращение",
            ),
        )
        worker.process_all()
        self.assertFalse(self.assigned_messages().exists())

    def test_stage_and_assignee_changes_are_separate_events(self):
        lead = self.lead()
        services.update_lead(
            self.owner,
            self.org.id,
            lead.id,
            {
                "version": lead.version,
                "stage": self.stage("Связались"),
                "assignee_id": str(self.owner_member.id),
            },
        )
        stage = events(EventType.LEAD_STAGE_CHANGED).get()
        self.assertEqual(stage.data["stage_id"], self.stage("Связались"))
        self.assertEqual(stage.data["from_stage_id"], self.stage("Новое"))
        assigned = events(EventType.LEAD_ASSIGNED).get()
        self.assertEqual(
            (assigned.data["previous_assignee_id"], assigned.data["assignee_id"]),
            (str(self.member.id), str(self.owner_member.id)),
        )
        services.update_lead(
            self.owner, self.org.id, lead.id, {"version": lead.version + 1}
        )
        self.assertEqual(DomainEvent.objects.count(), 3)

    def test_reassigned_lead_notifies_only_current_assignee(self):
        lead = self.lead()
        services.update_lead(
            self.owner,
            self.org.id,
            lead.id,
            {"version": lead.version, "assignee_id": str(self.owner_member.id)},
        )
        worker.process_all()
        # Уведомление о создании устарело: обращение уже у владельца, а он сам
        # себе его и назначил.
        self.assertFalse(self.assigned_messages().exists())

    def test_rolled_back_operation_leaves_no_event(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.lead()
            raise RuntimeError
        self.assertFalse(DomainEvent.objects.exists())
        self.assertFalse(EventDelivery.objects.exists())

    def test_archived_stage_publishes_move_for_each_lead(self):
        first, second = self.lead(), self.lead(title="Второе")
        pipeline.archive_stage(
            self.owner,
            self.org.id,
            self.stage("Новое"),
            {"move_to": self.stage("Согласовали поступление")},
        )
        moved = events(EventType.LEAD_STAGE_CHANGED)
        self.assertEqual({e.subject_id for e in moved}, {first.id, second.id})
        self.assertEqual({e.data["reason"] for e in moved}, {"stage_archived"})

    def test_failing_subscriber_is_retried_without_blocking_others(self):
        def failing(event):
            AuditEvent.objects.create(
                organization_id=event.organization_id,
                actor_id=event.actor_id,
                action="test.partial",
            )
            raise ValueError("данные клиента не должны попасть в журнал")

        handled = []
        self.subscribe("test.failing", failing)
        self.subscribe("test.ok", lambda event: handled.append(event.id))
        self.lead()
        with self.assertLogs("crm.events.worker", "WARNING") as logs:
            worker.process_all()
        self.assertNotIn("данные клиента", "".join(logs.output))
        self.assertEqual(len(handled), 1)
        self.assertEqual(self.assigned_messages().count(), 1)
        failed = EventDelivery.objects.get(subscriber="test.failing")
        self.assertEqual(
            (failed.status, failed.attempts, failed.last_error),
            (EventDelivery.Status.RETRY, 1, "ValueError"),
        )
        # Изменения упавшего подписчика откатываются вместе с ним.
        self.assertFalse(AuditEvent.objects.filter(action="test.partial").exists())

    def test_exhausted_attempts_mark_delivery_failed(self):
        self.subscribe("test.failing", lambda event: 1 / 0)
        self.lead()
        EventDelivery.objects.filter(subscriber="test.failing").update(
            attempts=worker.MAX_ATTEMPTS - 1
        )
        with self.assertLogs("crm.events.worker", "WARNING"):
            worker.process_all()
        failed = EventDelivery.objects.get(subscriber="test.failing")
        self.assertEqual(failed.status, EventDelivery.Status.FAILED)

    def test_delivery_without_subscriber_in_code_fails(self):
        self.subscribe("test.removed", lambda event: None)
        self.lead()
        registry.unregister("test.removed")
        worker.process_all()
        removed = EventDelivery.objects.get(subscriber="test.removed")
        self.assertEqual(
            (removed.status, removed.last_error),
            (EventDelivery.Status.FAILED, "unknown_subscriber"),
        )

    def test_assignee_from_other_company_is_ignored(self):
        lead = self.lead()
        publish(
            EventType.LEAD_ASSIGNED,
            organization_id=self.foreign.id,
            subject_id=lead.id,
            data={"assignee_id": self.member.id},
        )
        publish(
            EventType.LEAD_ASSIGNED,
            organization_id=self.org.id,
            subject_id=lead.id,
            data={"assignee_id": self.foreign_member.id},
        )
        worker.process_all()
        # Уведомление только по настоящему событию создания обращения.
        self.assertEqual(self.assigned_messages().count(), 1)

    def test_subscriber_names_are_unique(self):
        with self.assertRaises(ImproperlyConfigured):
            registry.register(ASSIGNED, [EventType.LEAD_CREATED], lambda e: None)


@skipUnless(
    connection.vendor == "postgresql",
    "Конкурентные транзакции проверяются на PostgreSQL",
)
class EventWorkerConcurrencyTests(TransactionTestCase):
    def test_parallel_workers_handle_delivery_once(self):
        org = Organization.objects.create(name="Центр")
        event = DomainEvent.objects.create(
            organization=org, type=EventType.LEAD_CREATED, subject_id=uuid.uuid4()
        )
        EventDelivery.objects.create(event=event, subscriber="test.count")
        handled = []
        subscriptions = Registry()
        subscriptions.register(
            "test.count", [EventType.LEAD_CREATED], lambda e: handled.append(e.id)
        )
        barrier = Barrier(2)

        def run(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return worker.process_one(subscriptions)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(handled, [event.id])
        delivery = EventDelivery.objects.get()
        self.assertEqual(
            (delivery.status, delivery.attempts), (EventDelivery.Status.DONE, 1)
        )
