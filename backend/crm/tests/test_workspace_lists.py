from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from crm.models import FollowUpTask, Lead, LeadActivity, RelatedContact
from crm.tests.test_sales import SalesFixtures


class WorkspaceListsTests(SalesFixtures):
    def get_list(self, tail="leads", **params):
        response = self.client.get("/api/" + self.url(tail) + "/", params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_large_pipeline_keeps_small_stage_and_bounds_history(self):
        new = self.stage("Новое")
        other = self.stage("Согласовали поступление")
        closed = self.stage("Поступил")
        rows = [
            Lead(
                organization=self.org,
                client=self.client_record,
                assignee=self.member,
                branch=self.branch,
                title=f"Тест {i}",
                urgent=i == 1,
                stage_id=other if i == 0 else new if i < 1000 else closed,
            )
            for i in range(1100)
        ]
        Lead.objects.bulk_create(rows)
        data = self.get_list(scope="open", board=1)
        self.assertEqual(data["total"], 1000)
        self.assertEqual(data["counts"], {new: 999, other: 1})
        self.assertEqual(len(data["items"]), 9)
        self.assertEqual(data["items"][0]["title"], "Тест 1")
        self.assertEqual(self.get_list(scope="open", stage=new, page=20)["total"], 999)
        archived = self.get_list(scope="archive", page=2)
        self.assertEqual(len(archived["items"]), 50)
        self.assertFalse(archived["has_more"])
        self.assertEqual(self.get_list(scope="archive", mine=1)["items"], [])
        card = self.get_list(f"clients/{self.client_record.id}", page=55)
        self.assertEqual(len(card["leads"]), 20)
        self.assertFalse(card["leads_more"])
        self.assertEqual(card["leads_total"], 1100)
        self.assertEqual(
            len(self.get_list("search", q="Тестовый")["items"][0]["leads"]), 3
        )

    def test_relative_phone_archive_scope_and_reopening(self):
        lead = self.lead()
        caller = RelatedContact.objects.create(
            client=lead.client,
            name="Тестовый контакт",
            relationship="Мать",
            phone="+7 700 000 00 02",
            phone_digits="77000000002",
        )
        Lead.objects.filter(pk=lead.pk).update(
            caller=caller, stage_id=self.stage("Отказ")
        )
        self.lead(assignee_id=str(self.owner_member.pk))
        self.client.force_login(self.manager)
        self.assertEqual(self.get_list(scope="open", board=1)["total"], 0)
        self.assertEqual(
            self.get_list(scope="archive", q="8 (700) 000-00-02")["total"], 1
        )
        self.assertEqual(
            self.get_list(scope="archive", q="Тестовый контакт")["total"], 1
        )
        result = self.post(
            self.url(f"leads/{lead.pk}"),
            {"stage": self.stage("Новое"), "version": lead.version},
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.get_list(scope="archive")["total"], 0)
        self.assertEqual(self.get_list(scope="open")["total"], 1)

    def test_old_comments_accessible(self):
        lead = self.lead()
        LeadActivity.objects.bulk_create(
            [LeadActivity(lead=lead, kind="comment", text=str(i)) for i in range(105)]
        )
        detail = self.get_list(f"leads/{lead.pk}", page=6)
        self.assertEqual(detail["activities_total"], 106)
        self.assertEqual(len(detail["activities"]), 6)
        self.assertFalse(detail["activities_more"])

    def test_my_day_links_keep_personal_scope(self):
        own = self.lead(assignee_id=str(self.owner_member.pk))
        other = self.lead()
        now = timezone.now()
        for lead in (own, other):
            FollowUpTask.objects.create(
                lead=lead, title="Тест", due_at=now - timedelta(hours=1)
            )
            Lead.objects.filter(pk=lead.pk).update(next_contact_at=now)
        for tail in ("tasks", "inbox", "contacts-due"):
            self.assertEqual(self.get_list(tail, mine=1)["total"], 1)
            self.assertEqual(self.get_list(tail)["total"], 2)
        calendar = self.get_list(
            "calendar",
            mine=1,
            start=timezone.localdate(now - timedelta(hours=1)).isoformat(),
        )
        self.assertEqual(sum(len(day["items"]) for day in calendar["days"]), 1)

    def test_unplanned_excludes_contacts_and_unfinished_tasks(self):
        self.lead()
        scheduled = self.lead()
        Lead.objects.filter(pk=scheduled.pk).update(next_contact_at=timezone.now())
        task = FollowUpTask.objects.create(
            lead=self.lead(), title="Выезд", due_at=timezone.now()
        )
        self.assertEqual(self.get_list(scope="open", unplanned=1)["total"], 1)
        task.completed_at = timezone.now()
        task.save()
        self.assertEqual(self.get_list(scope="open", unplanned=1)["total"], 2)

    @override_settings(LEGACY_AFTERCARE=True)
    def test_impossible_discharge_date_returns_validation_error(self):
        lead = self.lead()
        Lead.objects.filter(pk=lead.pk).update(stage_id=self.stage("Поступил"))
        response = self.post(
            self.url(f"leads/{lead.pk}/aftercare/discharge"),
            {"discharged_on": "2026-02-31"},
        )
        self.assertEqual(response.status_code, 400)
