from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from crm.aftercare.models import AftercareCase, AftercareCheckin
from crm.core.errors import ApiError
from crm.models import FollowUpTask, Lead, LeadActivity
from crm.sales import services as sales
from crm.tests.test_sales import SalesFixtures


@override_settings(LEGACY_AFTERCARE=True)
class AftercareFixtures(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.mother = sales.create_contact(
            self.owner,
            self.org.id,
            self.client_record.id,
            {"name": "Тестовая Мать", "relationship": "Мать"},
        )
        self.lead_record = self.lead(caller_id=str(self.mother.id), addiction="alcohol")
        self.admit(self.lead_record)

    def admit(self, lead):
        lead.refresh_from_db()
        sales.update_lead(
            self.owner,
            self.org.id,
            lead.id,
            {"version": lead.version, "stage": self.stage("Поступил")},
        )

    def discharge(self, days_ago=0, lead=None):
        day = timezone.localdate() - timedelta(days=days_ago)
        return self.post(
            self.url(f"leads/{(lead or self.lead_record).id}/aftercare/discharge"),
            {"discharged_on": day.isoformat()},
        )

    def record(self, checkin, outcome, note=""):
        return self.post(
            self.url(f"aftercare/checkins/{checkin.id}"),
            {"outcome": outcome, "note": note},
        )

    def first_open(self):
        return (
            AftercareCheckin.objects.filter(completed_at__isnull=True)
            .order_by("due_on")
            .first()
        )


class DischargeTests(AftercareFixtures):
    def test_discharge_plans_year_of_calls(self):
        response = self.discharge()
        self.assertEqual(response.status_code, 201, response.content)
        case = response.json()["case"]
        self.assertEqual(
            [c["label"] for c in case["checkins"]],
            [
                "1 неделя после выписки",
                "1 месяц после выписки",
                "3 месяца после выписки",
                "6 месяцев после выписки",
                "1 год после выписки",
            ],
        )
        tasks = FollowUpTask.objects.filter(lead=self.lead_record).order_by("due_at")
        self.assertEqual(len(tasks), 5)
        first = timezone.localtime(tasks[0].due_at)
        self.assertEqual(
            (tasks[0].kind, first.date(), first.hour),
            ("call", timezone.localdate() + timedelta(days=7), 11),
        )
        self.assertTrue(
            LeadActivity.objects.filter(
                lead=self.lead_record, kind="aftercare", text__contains="запланировано"
            ).exists()
        )
        self.assertEqual(self.discharge().status_code, 409)

    def test_only_admitted_leads_and_valid_dates(self):
        open_lead = self.lead(title="Ещё в работе")
        self.assertEqual(self.discharge(lead=open_lead).status_code, 409)
        self.assertEqual(self.discharge(days_ago=-1).status_code, 400)

    def test_late_discharge_skips_long_past_calls(self):
        self.discharge(days_ago=100)
        self.assertEqual(
            list(
                AftercareCheckin.objects.order_by("due_on").values_list(
                    "label", flat=True
                )
            ),
            ["6 месяцев после выписки", "1 год после выписки"],
        )


class CheckinTests(AftercareFixtures):
    def setUp(self):
        super().setUp()
        self.discharge()

    def test_outcomes_schedule_followups(self):
        checkin = self.first_open()
        self.assertEqual(self.record(checkin, "struggling", "Тяжело").status_code, 200)
        checkin.refresh_from_db()
        self.assertEqual(checkin.outcome, "struggling")
        self.assertIsNotNone(checkin.task.completed_at)
        extra = AftercareCheckin.objects.get(label="Дополнительный звонок")
        self.assertEqual(extra.due_on, timezone.localdate() + timedelta(days=7))
        self.record(extra, "no_contact")
        retry = AftercareCheckin.objects.get(label="Повторная попытка связаться")
        self.assertEqual(retry.due_on, timezone.localdate() + timedelta(days=3))
        self.assertEqual(self.record(checkin, "stable").status_code, 409)
        self.assertEqual(self.record(retry, "maybe").status_code, 400)

    def test_relapse_opens_readmission_and_stops_plan(self):
        response = self.record(self.first_open(), "relapse", "Сорвался")
        self.assertEqual(response.status_code, 200, response.content)
        case = AftercareCase.objects.get()
        readmission = case.readmission
        self.assertEqual(case.status, "relapse")
        self.assertEqual(
            (
                readmission.title,
                readmission.source,
                readmission.client_id,
                readmission.caller_id,
                readmission.urgent,
                readmission.addiction,
            ),
            (
                "Повторное поступление",
                "Повторное обращение",
                self.client_record.id,
                self.mother.id,
                True,
                "alcohol",
            ),
        )
        self.assertFalse(
            AftercareCheckin.objects.filter(completed_at__isnull=True).exists()
        )
        self.assertEqual(
            FollowUpTask.objects.filter(
                lead=self.lead_record, completed_at__isnull=True
            ).count(),
            0,
        )

    def test_aftercare_call_is_closed_by_outcome_not_from_tasks(self):
        task = self.first_open().task
        response = self.post(
            self.url(f"tasks/{task.id}"), {"version": task.version, "completed": True}
        )
        self.assertEqual(response.status_code, 409)
        moved = self.post(
            self.url(f"tasks/{task.id}"),
            {"version": task.version, "due_at": task.due_at.isoformat()},
        )
        self.assertEqual(moved.status_code, 200)
        self.assertTrue(moved.json()["aftercare"])

    def test_finishing_plan_completes_case(self):
        while (checkin := self.first_open()) is not None:
            self.record(checkin, "stable")
        self.assertEqual(AftercareCase.objects.get().status, "completed")

    def test_close_case_as_lost(self):
        case = AftercareCase.objects.get()
        stale = self.post(
            self.url(f"aftercare/{case.id}/close"), {"status": "lost", "version": 99}
        )
        self.assertEqual(stale.status_code, 409)
        closed = self.post(
            self.url(f"aftercare/{case.id}/close"),
            {"status": "lost", "version": case.version},
        )
        self.assertEqual(closed.json()["case"]["status"], "lost")
        self.assertFalse(
            AftercareCheckin.objects.filter(completed_at__isnull=True).exists()
        )
        again = self.post(
            self.url(f"aftercare/{case.id}/close"),
            {"status": "completed", "version": case.version + 1},
        )
        self.assertEqual(again.status_code, 409)


class AftercareAccessTests(AftercareFixtures):
    def test_manager_sees_only_own_cases(self):
        self.discharge()
        other_client = sales.create_client(self.owner, self.org.id, {"name": "Другой"})
        hidden = self.lead(
            client_id=str(other_client.id), assignee_id=str(self.owner_member.id)
        )
        self.admit(hidden)
        self.discharge(lead=hidden)
        listed = self.client.get(f"/api/{self.url('aftercare')}/").json()
        self.assertEqual(listed["counts"]["active"], 2)
        self.client.force_login(self.manager)
        own = self.client.get(f"/api/{self.url('aftercare')}/").json()
        self.assertEqual(
            [c["lead_id"] for c in own["items"]], [str(self.lead_record.id)]
        )
        hidden_checkin = AftercareCheckin.objects.filter(case__lead=hidden).first()
        self.assertEqual(self.record(hidden_checkin, "stable").status_code, 404)
        hidden_case = AftercareCase.objects.get(lead=hidden)
        closed = self.post(
            self.url(f"aftercare/{hidden_case.id}/close"),
            {"status": "lost", "version": hidden_case.version},
        )
        self.assertEqual(closed.status_code, 404)


class ReferralTests(AftercareFixtures):
    def test_graduate_can_be_referrer(self):
        self.discharge()
        graduates = self.client.get(f"/api/{self.url('graduates')}/").json()["items"]
        self.assertEqual(
            graduates, [{"id": str(self.client_record.id), "name": "Тестовый клиент"}]
        )
        friend = sales.create_client(
            self.owner, self.org.id, {"name": "Друг выпускника"}
        )
        lead = self.lead(
            client_id=str(friend.id),
            source="Рекомендация выпускника",
            referrer_id=str(self.client_record.id),
        )
        self.assertEqual(lead.referrer, self.client_record)
        counted = self.client.get(f"/api/{self.url('aftercare')}/").json()
        self.assertEqual(counted["counts"]["referrals"], 1)
        with self.assertRaisesMessage(ApiError, "Выпускник не найден"):
            self.lead(client_id=str(friend.id), referrer_id=str(friend.id))
        with self.assertRaises(ApiError):
            self.lead(client_id=str(friend.id), referrer_id=str(self.foreign_client.id))
        self.assertEqual(Lead.objects.filter(referrer__isnull=False).count(), 1)


class AdmissionOnlyTests(AftercareFixtures):
    def test_old_tasks_are_preserved_but_hidden_in_sales(self):
        self.discharge()
        with self.settings(LEGACY_AFTERCARE=False):
            self.assertEqual(self.discharge().status_code, 410)
            self.assertEqual(self.record(self.first_open(), "stable").status_code, 410)
            self.assertEqual(
                self.client.get(f"/api/{self.url('tasks')}/").json()["total"], 0
            )
            path = self.url(f"leads/{self.lead_record.id}")
            self.assertEqual(self.client.get(f"/api/{path}/").json()["task_count"], 0)
            self.assertNotIn(
                "aftercare", self.client.get(f"/api/{self.url('analytics')}/").json()
            )
            self.assertEqual(FollowUpTask.objects.count(), 5)
