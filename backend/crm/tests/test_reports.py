from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from crm.aftercare import services as aftercare
from crm.aftercare.models import AftercareCheckin
from crm.intake import forms
from crm.models import Lead
from crm.sales import services as sales
from crm.tests.test_sales import SalesFixtures


class RehabReportTests(SalesFixtures):
    def report(self, query=""):
        response = self.client.get(f"/api/{self.url('analytics')}/{query}")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def move(self, lead, stage, **extra):
        lead.refresh_from_db()
        return sales.update_lead(
            self.owner,
            self.org.id,
            lead.id,
            {"version": lead.version, "stage": self.stage(stage), **extra},
        )

    def test_funnel_counts_how_far_period_leads_went(self):
        self.lead()
        consulted = self.lead()
        self.move(consulted, "Связались")
        admitted = self.lead(addiction="alcohol")
        self.move(admitted, "Согласовали поступление")
        self.move(admitted, "Поступил")
        refused = self.lead(addiction="drugs")
        self.move(refused, "Отказ", refusal_reason="Дорого")
        funnel = {row["stage"]: row["count"] for row in self.report()["funnel"]}
        self.assertEqual(
            funnel,
            {
                "Новое": 4,
                "Связались": 2,
                "Согласовали поступление": 1,
                "Поступил": 1,
            },
        )
        addictions = {row["name"]: row for row in self.report()["addictions"]}
        self.assertEqual(addictions["Алкоголь"]["conversion"], 1.0)
        self.assertEqual(addictions["Наркотики"]["admitted"], 0)

    def test_time_to_admission(self):
        lead = self.lead()
        Lead.objects.filter(pk=lead.pk).update(
            created_at=timezone.now() - timedelta(days=3)
        )
        self.move(lead, "Поступил")
        data = self.report()["time_to_admission"]
        self.assertAlmostEqual(data["median_days"], 3.0, delta=0.1)

    def test_campaigns_show_site_leads_and_conversion(self):
        form = forms.create_form(self.owner, self.org.id, {"name": "Сайт"})
        winter, _ = forms.submit(
            form.public_key,
            {
                "name": "Посетитель",
                "phone": "+77050000001",
                "utm_source": "instagram",
                "utm_campaign": "winter",
            },
        )
        forms.submit(form.public_key, {"name": "Другой", "phone": "+77050000002"})
        self.move(winter, "Поступил")
        campaigns = {row["name"]: row for row in self.report()["campaigns"]}
        self.assertEqual(
            campaigns["instagram / winter"],
            {
                "name": "instagram / winter",
                "created": 1,
                "admitted": 1,
                "conversion": 1.0,
            },
        )
        self.assertEqual(campaigns["Без UTM-меток"]["admitted"], 0)

    @override_settings(LEGACY_AFTERCARE=True)
    def test_aftercare_relapses_readmissions_and_referrals(self):
        lead = self.lead()
        self.move(lead, "Поступил")
        aftercare.discharge(
            self.owner,
            self.org.id,
            lead.id,
            {"discharged_on": timezone.localdate().isoformat()},
        )
        checkin = AftercareCheckin.objects.order_by("due_on").first()
        aftercare.record_checkin(
            self.owner, self.org.id, checkin.id, {"outcome": "relapse"}
        )
        readmission = Lead.objects.get(title="Повторное поступление")
        self.move(readmission, "Поступил")
        friend = sales.create_client(self.owner, self.org.id, {"name": "Друг"})
        self.lead(client_id=str(friend.id), referrer_id=str(self.client_record.id))
        data = self.report()["aftercare"]
        self.assertEqual(
            data,
            {
                "active": 0,
                "discharged": 1,
                "relapses": 1,
                "relapse_rate": 1.0,
                "readmitted": 1,
                "referrals": 1,
            },
        )

    def test_team_response_speed_and_manager_scope(self):
        fast = self.lead()
        Lead.objects.filter(pk=fast.pk).update(
            first_response_at=fast.created_at + timedelta(minutes=10)
        )
        team = {row["name"]: row for row in self.report()["team"]}
        self.assertEqual(team["Менеджер"]["response_minutes"], 10)
        self.client.force_login(self.manager)
        own = self.report()
        self.assertIsNone(own["team"])
        self.assertEqual(own["totals"]["created"], 1)
