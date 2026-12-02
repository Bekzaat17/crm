import uuid
from datetime import timedelta
from io import StringIO

from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.utils import timezone

from crm.core.models import RateLimitBucket
from crm.events.models import DomainEvent, EventDelivery
from crm.events.types import EventType
from crm.notifications.models import (
    Notification,
    OutboundMessage,
    ReminderDispatch,
)
from crm.retention import purge
from crm.tests.test_sales import SalesFixtures


class RetentionTests(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()

    def ago(self, **delta):
        return self.now - timedelta(**delta)

    def outbound(self, key, status, age_days):
        message = OutboundMessage.objects.create(
            channel="email",
            kind="test",
            dedup_key=key,
            status=status,
            user=self.manager,
        )
        OutboundMessage.objects.filter(pk=message.pk).update(
            created_at=self.ago(days=age_days)
        )
        return message

    def event(self, status, age_days):
        event = DomainEvent.objects.create(
            organization=self.org,
            type=EventType.LEAD_CREATED,
            subject_id=uuid.uuid4(),
            occurred_at=self.ago(days=age_days),
        )
        EventDelivery.objects.create(event=event, subscriber="test", status=status)
        return event

    def test_purges_only_finished_and_expired_records(self):
        old_sent = self.outbound("old-sent", "sent", 40)
        old_pending = self.outbound("old-pending", "pending", 40)
        fresh_sent = self.outbound("fresh-sent", "sent", 1)
        notice = Notification.objects.create(
            user=self.manager,
            organization=self.org,
            kind="test",
            dedup_key="old-notice",
            text="Тест",
            url="/",
        )
        Notification.objects.filter(pk=notice.pk).update(created_at=self.ago(days=100))
        done = self.event("done", 40)
        waiting = self.event("retry", 40)
        recent = self.event("done", 1)
        for key, age in (("old", 3), ("new", 0)):
            ReminderDispatch.objects.create(
                kind="task",
                object_id=uuid.uuid4(),
                due_at=self.ago(days=age, hours=1),
                user=self.manager,
            )
            RateLimitBucket.objects.create(key=key, started_at=self.ago(days=age))
        Session.objects.create(
            session_key="expired-session", session_data="", expire_date=self.ago(days=1)
        )

        counts = purge(self.now)

        self.assertEqual(counts["Отправленные сообщения очереди"], 1)
        self.assertEqual(
            set(OutboundMessage.objects.values_list("pk", flat=True)),
            {old_pending.pk, fresh_sent.pk},
        )
        self.assertNotIn(
            old_sent.pk, OutboundMessage.objects.values_list("pk", flat=True)
        )
        self.assertFalse(Notification.objects.filter(pk=notice.pk).exists())
        self.assertEqual(
            set(DomainEvent.objects.values_list("pk", flat=True)),
            {waiting.pk, recent.pk},
        )
        self.assertFalse(DomainEvent.objects.filter(pk=done.pk).exists())
        self.assertEqual(ReminderDispatch.objects.count(), 1)
        self.assertEqual(
            list(RateLimitBucket.objects.values_list("key", flat=True)), ["new"]
        )
        self.assertFalse(Session.objects.filter(session_key="expired-session").exists())
        self.assertEqual(sum(purge(self.now).values()), 0)

    def test_command_reports_counts(self):
        out = StringIO()
        call_command("purge_expired", stdout=out)
        self.assertIn("Истёкшие сессии:", out.getvalue())
