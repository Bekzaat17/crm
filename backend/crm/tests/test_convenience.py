from datetime import datetime, time, timedelta

from django.utils import timezone

from crm.core.crypto import decrypt
from crm.events import worker
from crm.models import FollowUpTask, Lead
from crm.notifications.models import (
    Notification,
    NotificationPreference,
    OutboundMessage,
)
from crm.notifications.reminders import schedule_reminders
from crm.sales import services as sales
from crm.sales.calls import log_call
from crm.tests.test_sales import SalesFixtures


class NotificationCenterTests(SalesFixtures):
    def feed(self, org=None):
        return self.client.get(
            f"/api/organizations/{(org or self.org).id}/notifications/feed/"
        )

    def test_assignment_appears_in_crm_and_can_be_read(self):
        NotificationPreference.objects.create(user=self.manager, email=True)
        lead = self.lead()  # владелец назначает менеджеру
        worker.process_all()
        self.client.force_login(self.manager)
        data = self.feed().json()
        self.assertEqual(data["unread"], 1)
        item = data["items"][0]
        self.assertEqual(item["url"], f"/c/{self.org.id}/leads/{lead.id}")
        # В CRM — короткий текст, во внешний канал — с призывом открыть CRM.
        self.assertEqual(item["text"], "Вам назначено обращение.")
        email = OutboundMessage.objects.get(user=self.manager, kind="lead.assigned")
        self.assertIn("Откройте CRM", decrypt(email.body))
        marked = self.post(
            f"organizations/{self.org.id}/notifications/feed/read",
            {"ids": [item["id"]]},
        )
        self.assertEqual(marked.json(), {"marked": 1})
        self.assertEqual(self.feed().json()["unread"], 0)

    def test_feed_is_per_company_and_validated(self):
        self.lead()
        worker.process_all()
        self.client.force_login(self.manager)
        self.assertEqual(self.feed(self.foreign).status_code, 404)
        counter = self.client.get(
            f"/api/organizations/{self.org.id}/notifications/feed/", {"items": "0"}
        ).json()
        self.assertEqual(counter, {"items": [], "unread": 1})
        bad = self.post(
            f"organizations/{self.org.id}/notifications/feed/read", {"ids": "all"}
        )
        self.assertEqual(bad.status_code, 400)
        everything = self.post(
            f"organizations/{self.org.id}/notifications/feed/read", {"all": True}
        )
        self.assertEqual(everything.json(), {"marked": 1})

    def test_reminders_are_also_in_the_crm(self):
        lead = self.lead()
        FollowUpTask.objects.create(
            lead=lead,
            created_by=self.owner,
            title="Позвонить",
            due_at=timezone.now() - timedelta(minutes=1),
        )
        schedule_reminders()
        schedule_reminders()
        reminder = Notification.objects.filter(kind="reminder.task")
        self.assertEqual(reminder.count(), 1)
        self.assertEqual(reminder.get().user, self.manager)


class GlobalSearchTests(SalesFixtures):
    def search(self, query):
        return self.client.get(f"/api/{self.url('search')}/", {"q": query}).json()

    def test_finds_by_relative_phone_and_shows_leads(self):
        sales.create_contact(
            self.owner,
            self.org.id,
            self.client_record.id,
            {
                "name": "Тестовая Мать",
                "relationship": "Мать",
                "phone": "+7 701 555 44 33",
            },
        )
        lead = self.lead()
        items = self.search("8 701 555 44 33")["items"]
        self.assertEqual([i["id"] for i in items], [str(self.client_record.id)])
        self.assertEqual(items[0]["leads"][0]["id"], str(lead.id))
        self.assertEqual(
            self.search("Тестовая Мать")["items"][0]["name"], "Тестовый клиент"
        )
        self.assertEqual(self.search("x"), {"items": []})

    def test_manager_finds_only_own_cards(self):
        self.lead(assignee_id=str(self.owner_member.id))
        self.client.force_login(self.manager)
        self.assertEqual(self.search("Тестовый")["items"], [])


class MyDayTests(SalesFixtures):
    def my_day(self):
        return self.client.get(f"/api/{self.url('my-day')}/").json()

    def test_collects_what_to_do_today(self):
        waiting = self.lead(title="Без ответа")
        answered = self.lead(title="Отвеченное")
        log_call(self.owner, self.org.id, answered.id, {"outcome": "no_answer"})
        now = timezone.now()
        evening = timezone.make_aware(
            datetime.combine(timezone.localdate(), time(23, 30))
        )
        FollowUpTask.objects.create(
            lead=answered,
            created_by=self.owner,
            title="Просрочена",
            due_at=now - timedelta(hours=1),
        )
        if evening > now:
            FollowUpTask.objects.create(
                lead=answered, created_by=self.owner, title="Сегодня", due_at=evening
            )
        FollowUpTask.objects.create(
            lead=answered,
            created_by=self.owner,
            title="Завтра",
            due_at=evening + timedelta(days=1),
        )
        self.client.force_login(self.manager)
        data = self.my_day()
        self.assertEqual([i["id"] for i in data["waiting"]["items"]], [str(waiting.id)])
        self.assertEqual([t["title"] for t in data["overdue"]["items"]], ["Просрочена"])
        self.assertEqual(
            [t["title"] for t in data["today"]["items"]],
            ["Сегодня"] if evening > now else [],
        )
        # «Не ответили» назначило перезвон через 30 минут: он в «Моём дне»,
        # если не перешёл за полночь.
        callback = Lead.objects.get(pk=answered.pk).next_contact_at
        tomorrow = timezone.make_aware(
            datetime.combine(timezone.localdate() + timedelta(days=1), time.min)
        )
        self.assertEqual(
            [c["id"] for c in data["contacts"]["items"]],
            [str(answered.id)] if callback < tomorrow else [],
        )
        self.assertIsNone(data["team"])

    def test_leader_sees_team_summary_and_only_own_items(self):
        self.lead()
        data = self.my_day()
        self.assertEqual(data["waiting"]["count"], 0)
        self.assertEqual(data["team"], {"waiting": 1, "overdue": 0})
        self.assertEqual(Lead.objects.count(), 1)
