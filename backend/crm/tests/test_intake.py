import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.test import Client as HttpClient
from django.test import TransactionTestCase
from django.utils import timezone

from crm.core.errors import ApiError
from crm.events.types import EventType
from crm.intake import distribution, forms, services
from crm.models import (
    DistributionRule,
    DomainEvent,
    Lead,
    LeadActivity,
    LeadAttribution,
    Membership,
    Organization,
)
from crm.organizations.models import Branch
from crm.sales import calls
from crm.sales import services as sales
from crm.sales.setup import prepare_company
from crm.tests.test_sales import SalesFixtures

User = get_user_model()


class IntakeFixtures(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.second = Membership.objects.create(
            user=User.objects.create_user(
                email="second@sales.test", name="Второй", password="Sales-River-5748!"
            ),
            organization=self.org,
            role="manager",
        )

    def inquiry(self, actor=None, **data):
        payload = {"phone": "+7 701 000 00 11", "caller_name": "Тестовая мать"}
        payload.update(data)
        return services.take_inquiry(actor or self.owner, self.org.id, payload)

    def use_rule(self, mode, *members):
        distribution.update_rule(
            self.owner,
            self.org.id,
            {
                "version": distribution.rule_for(self.org.id).version,
                "mode": mode,
                "participants": [str(m.id) for m in members],
            },
        )


class CallOutcomeTests(IntakeFixtures):
    def test_no_answer_schedules_callback_and_marks_response(self):
        lead = self.lead()
        self.assertIsNone(lead.first_response_at)
        before = timezone.now()
        response = self.post(
            self.url(f"leads/{lead.id}/calls"), {"outcome": "no_answer"}
        )
        self.assertEqual(response.status_code, 201, response.content)
        lead.refresh_from_db()
        self.assertIsNotNone(lead.first_response_at)
        self.assertAlmostEqual(
            lead.next_contact_at,
            before + timedelta(minutes=30),
            delta=timedelta(seconds=30),
        )
        self.assertTrue(
            LeadActivity.objects.filter(
                lead=lead, kind="call", text="Звонок: не ответили"
            ).exists()
        )
        event = DomainEvent.objects.get(type=EventType.LEAD_CONTACTED)
        self.assertEqual(event.data["outcome"], "no_answer")

    def test_reached_completes_planned_callback_and_keeps_first_response(self):
        lead = self.lead()
        Lead.objects.filter(pk=lead.pk).update(
            next_contact_at=timezone.now() - timedelta(minutes=5)
        )
        calls.log_call(self.owner, self.org.id, lead.id, {"outcome": "busy"})
        first = Lead.objects.get(pk=lead.pk).first_response_at
        calls.log_call(
            self.owner, self.org.id, lead.id, {"outcome": "reached", "note": "Едут"}
        )
        lead.refresh_from_db()
        self.assertIsNone(lead.next_contact_at)
        self.assertEqual(lead.first_response_at, first)

    def test_explicit_callback_and_unknown_outcome(self):
        lead = self.lead()
        at = timezone.now() + timedelta(days=1)
        calls.log_call(
            self.owner,
            self.org.id,
            lead.id,
            {"outcome": "no_answer", "next_contact_at": at.isoformat()},
        )
        lead.refresh_from_db()
        self.assertEqual(lead.next_contact_at, at)
        with self.assertRaisesMessage(ApiError, "итог звонка"):
            calls.log_call(self.owner, self.org.id, lead.id, {"outcome": "maybe"})

    def test_manager_cannot_log_call_on_hidden_lead(self):
        hidden = self.lead(assignee_id=str(self.owner_member.id))
        self.client.force_login(self.manager)
        response = self.post(
            self.url(f"leads/{hidden.id}/calls"), {"outcome": "reached"}
        )
        self.assertEqual(response.status_code, 404)


class InboxTests(IntakeFixtures):
    def test_inbox_lists_unanswered_open_leads_urgent_first(self):
        calm = self.lead(title="Спокойное")
        urgent = self.lead(title="Срочное", urgent=True)
        answered = self.lead(title="Отвеченное")
        calls.log_call(self.owner, self.org.id, answered.id, {"outcome": "reached"})
        moved = self.lead(title="Перенесённое")
        sales.update_lead(
            self.owner,
            self.org.id,
            moved.id,
            {"version": moved.version, "stage": self.stage("Связались")},
        )
        items = self.client.get(f"/api/{self.url('inbox')}/").json()["items"]
        self.assertEqual([i["id"] for i in items], [str(urgent.id), str(calm.id)])

    def test_manager_sees_only_own_inbox(self):
        self.lead(title="Моё")
        self.lead(title="Чужое", assignee_id=str(self.owner_member.id))
        self.client.force_login(self.manager)
        items = self.client.get(f"/api/{self.url('inbox')}/").json()["items"]
        self.assertEqual([i["title"] for i in items], ["Моё"])


class InquiryTests(IntakeFixtures):
    def test_relative_call_creates_patient_card_and_caller(self):
        lead = self.inquiry(
            relationship="Мать",
            comment="Сын пьёт неделю",
            source="Звонок",
            urgent=True,
        )
        self.assertEqual(lead.client.name, services.UNKNOWN_PATIENT)
        self.assertEqual(lead.client.phone, "")
        self.assertEqual(
            (lead.caller.name, lead.caller.relationship, lead.caller.phone_digits),
            ("Тестовая мать", "Мать", "77010000011"),
        )
        self.assertEqual((lead.source, lead.urgent), ("Звонок", True))
        self.assertEqual(lead.assignee, self.owner_member)
        self.assertTrue(
            LeadActivity.objects.filter(
                lead=lead, kind="comment", text="Сын пьёт неделю"
            ).exists()
        )

    def test_patient_call_and_repeat_call_reuse_existing_card(self):
        first = self.inquiry(caller_name="Тестовый пациент")
        self.assertEqual(first.client.name, "Тестовый пациент")
        self.assertIsNone(first.caller_id)
        mother = self.inquiry(relationship="Мать", phone="+7 702 000 00 22")
        again = self.inquiry(
            client_id=str(mother.client_id),
            relationship="Мать",
            phone="8 702 000 00 22",
        )
        self.assertEqual(again.client_id, mother.client_id)
        self.assertEqual(again.caller_id, mother.caller_id)

    def test_returning_family_keeps_previous_admission(self):
        first = self.inquiry(relationship="Мать")
        sales.update_lead(
            self.owner,
            self.org.id,
            first.id,
            {"version": first.version, "stage": self.stage("Поступил")},
        )
        data = self.client.get(
            f"/api/{self.url('inquiries/lookup')}/?phone=87010000011"
        ).json()["matches"][0]
        self.assertEqual(data["previous"]["stage"], "Поступил")
        self.assertEqual(data["relationship"], "Мать")
        self.assertEqual(data["open_leads"], [])
        again = self.inquiry(client_id=str(first.client_id), relationship="Мать")
        self.assertTrue(again.is_repeat)
        self.assertFalse(again.relapse)
        self.assertEqual(again.title, "Повторное обращение")
        brother = self.inquiry(
            client_id=str(first.client_id),
            relationship="Брат",
            caller_name="Брат",
            relapse=True,
        )
        self.assertTrue(brother.relapse)
        self.assertTrue(brother.is_repeat)
        self.assertNotEqual(first.caller_id, brother.caller_id)
        shared = self.client.get(
            f"/api/{self.url('inquiries/lookup')}/?phone=87010000011"
        ).json()["matches"][0]
        self.assertEqual(shared["caller_name"], "")
        self.assertCountEqual(
            [c["relationship"] for c in shared["callers"]], ["Мать", "Брат"]
        )
        first.refresh_from_db()
        self.assertFalse(first.relapse)
        self.assertEqual(first.stage.kind, "admitted")

    def test_relapse_does_not_require_previous_crm_record(self):
        lead = self.inquiry(relapse=True)
        self.assertTrue(lead.relapse)
        self.assertFalse(lead.is_repeat)
        with self.assertRaises(ApiError):
            self.inquiry(relapse="yes")

    def test_caller_without_phone_is_not_matched_to_other_contacts(self):
        mother = self.inquiry(relationship="Мать")
        brother = services.register(
            self.owner,
            self.org.id,
            services.Inquiry(phone="", caller_name="Брат", relationship="Брат"),
            branch=self.branch,
            fallback=self.owner_member,
            client=mother.client,
            note="Тест",
            by_staff=True,
        )
        self.assertNotEqual(brother.caller_id, mother.caller_id)
        no_phone = services.register(
            self.owner,
            self.org.id,
            services.Inquiry(phone="", caller_name="Сестра", relationship="Сестра"),
            branch=self.branch,
            fallback=self.owner_member,
            client=mother.client,
            note="Тест",
            by_staff=True,
        )
        self.assertNotEqual(no_phone.caller_id, brother.caller_id)

    def test_phone_must_be_complete(self):
        with self.assertRaisesMessage(ApiError, "полностью"):
            self.inquiry(phone="123")

    def test_auto_assignment_and_manager_limits(self):
        self.use_rule("round_robin", self.member, self.second)
        response = self.post(
            self.url("inquiries"),
            {"phone": "+77010000033", "caller_name": "Отец", "assignee": "auto"},
        )
        self.assertEqual(response.json()["assignee_id"], str(self.member.id))
        self.client.force_login(self.manager)
        forbidden = self.post(
            self.url("inquiries"),
            {
                "phone": "+77010000044",
                "caller_name": "Брат",
                "assignee": str(self.second.id),
            },
        )
        self.assertEqual(forbidden.status_code, 403)
        queued = self.post(
            self.url("inquiries"),
            {"phone": "+77010000044", "caller_name": "Брат", "assignee": "auto"},
        ).json()
        self.assertEqual(
            (queued["assignee_id"], queued["visible"]), (str(self.second.id), False)
        )

    def test_lookup_hides_cards_of_other_managers(self):
        own = self.inquiry(self.manager, relationship="Мать")
        self.inquiry(relationship="Жена", phone="+7 701 000 00 11")
        self.client.force_login(self.manager)
        data = self.client.get(
            f"/api/{self.url('inquiries/lookup')}/?phone=87010000011"
        ).json()
        self.assertEqual(
            [m["client_id"] for m in data["matches"]], [str(own.client_id)]
        )
        self.assertEqual(data["matches"][0]["matched"], "Тестовая мать (Мать)")
        self.assertEqual(data["hidden"], 1)
        short = self.client.get(f"/api/{self.url('inquiries/lookup')}/?phone=12")
        self.assertEqual(short.json(), {"matches": [], "hidden": 0})


class DistributionTests(IntakeFixtures):
    def test_round_robin_cycles_participants(self):
        self.use_rule("round_robin", self.member, self.second)
        assignees = [self.inquiry(assignee="auto").assignee for _ in range(3)]
        self.assertEqual(assignees, [self.member, self.second, self.member])

    def test_least_loaded_prefers_free_manager(self):
        self.lead()
        self.lead()
        self.use_rule("least_loaded", self.member, self.second)
        self.assertEqual(self.inquiry(assignee="auto").assignee, self.second)

    def test_manual_mode_keeps_lead_with_creator(self):
        self.assertEqual(self.inquiry(assignee="auto").assignee, self.owner_member)

    def test_rule_validation_and_permissions(self):
        with self.assertRaisesMessage(ApiError, "Выберите сотрудников"):
            self.use_rule("round_robin")
        with self.assertRaisesMessage(ApiError, "недоступен"):
            self.use_rule("round_robin", self.foreign_member)
        self.client.force_login(self.manager)
        response = self.post(self.url("distribution"), {"mode": "manual", "version": 1})
        self.assertEqual(response.status_code, 403)

    def test_disabled_participant_is_skipped(self):
        self.use_rule("round_robin", self.member, self.second)
        Membership.objects.filter(pk=self.member.pk).update(is_active=False)
        self.assertEqual(self.inquiry(assignee="auto").assignee, self.second)


class BranchDistributionTests(IntakeFixtures):
    def setUp(self):
        super().setUp()
        self.city = Branch.objects.create(organization=self.org, name="Второй город")
        self.third = Membership.objects.create(
            user=User.objects.create_user(
                email="third@sales.test", name="Третий", password="Sales-River-5748!"
            ),
            organization=self.org,
            role="manager",
            branch=self.city,
        )

    def auto(self, branch):
        return self.inquiry(assignee="auto", branch_id=str(branch.id)).assignee

    def test_branch_leads_go_to_branch_staff_and_unassigned(self):
        Membership.objects.filter(pk=self.second.pk).update(branch=self.branch)
        self.use_rule("round_robin", self.member, self.second, self.third)
        # Второй город: сотрудник филиала и менеджер без филиала, по очереди.
        self.assertEqual(
            [self.auto(self.city) for _ in range(3)],
            [self.member, self.third, self.member],
        )
        # Основной филиал: «Третий» из другого города не участвует.
        main = [self.auto(self.branch) for _ in range(3)]
        self.assertEqual(main, [self.second, self.member, self.second])

    def test_branch_without_staff_falls_back_to_all(self):
        Membership.objects.filter(pk=self.member.pk).update(branch=self.branch)
        self.use_rule("round_robin", self.member)
        self.assertEqual(self.auto(self.city), self.member)


class WebFormTests(IntakeFixtures):
    def setUp(self):
        super().setUp()
        self.form = forms.create_form(self.owner, self.org.id, {"name": "Главная"})
        self.site = HttpClient()

    def submit(self, key=None, content_type="application/json", **data):
        payload = {"name": "Тестовый посетитель", "phone": "+7 705 000 00 55"}
        payload.update(data)
        body = (
            json.dumps(payload)
            if content_type == "application/json"
            else "&".join(f"{k}={v}" for k, v in payload.items())
        )
        return self.site.post(
            f"/api/public/forms/{key or self.form.public_key}/",
            data=body,
            content_type=content_type,
        )

    def test_submission_creates_lead_with_attribution(self):
        response = self.submit(
            comment="Нужна консультация",
            utm_source="instagram",
            utm_campaign="winter",
            page="https://center.example/promo",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response["Access-Control-Allow-Origin"], "*")
        lead = LeadAttribution.objects.get(form=self.form).lead
        self.assertEqual(
            (lead.source, lead.assignee, lead.client.name),
            ("Сайт", self.owner_member, "Тестовый посетитель"),
        )
        attribution = LeadAttribution.objects.get(lead=lead)
        self.assertEqual(
            (attribution.utm_source, attribution.utm_campaign, attribution.form),
            ("instagram", "winter", self.form),
        )
        event = DomainEvent.objects.get(type=EventType.LEAD_CREATED, subject_id=lead.id)
        self.assertIsNone(event.actor_id)

    def test_repeat_submission_returns_same_lead(self):
        self.assertEqual(self.submit().status_code, 201)
        self.assertEqual(self.submit(phone="87050000055").status_code, 200)
        self.assertEqual(LeadAttribution.objects.count(), 1)

    def test_form_encoded_and_preflight(self):
        response = self.submit(content_type="application/x-www-form-urlencoded")
        self.assertEqual(response.status_code, 201, response.content)
        preflight = self.site.options(f"/api/public/forms/{self.form.public_key}/")
        self.assertEqual(preflight.status_code, 204)
        self.assertEqual(preflight["Access-Control-Allow-Methods"], "POST, OPTIONS")

    def test_honeypot_inactive_form_and_rotated_key(self):
        self.assertEqual(self.submit(website="spam.example").status_code, 201)
        self.assertFalse(
            Lead.objects.filter(title__startswith="Заявка с сайта").exists()
        )
        old_key = self.form.public_key
        forms.rotate_key(self.owner, self.org.id, self.form.id)
        self.assertEqual(self.submit(key=old_key).status_code, 404)
        self.form.refresh_from_db()
        forms.update_form(
            self.owner,
            self.org.id,
            self.form.id,
            {"version": self.form.version, "is_active": False},
        )
        self.assertEqual(self.submit().status_code, 404)

    def test_submissions_are_rate_limited_by_address(self):
        statuses = [
            self.submit(phone=f"+7705000{n:04d}").status_code for n in range(11)
        ]
        self.assertEqual(statuses[-1], 429)
        self.assertNotIn(429, statuses[:-1])

    def test_distribution_applies_to_site_leads(self):
        self.use_rule("round_robin", self.second)
        self.submit()
        lead = LeadAttribution.objects.get(form=self.form).lead
        self.assertEqual(lead.assignee, self.second)

    def test_manager_cannot_manage_forms(self):
        self.client.force_login(self.manager)
        self.assertEqual(
            self.client.get(f"/api/{self.url('web-forms')}/").status_code, 403
        )
        response = self.post(self.url("web-forms"), {"name": "Новая"})
        self.assertEqual(response.status_code, 403)


class ResponseAnalyticsTests(IntakeFixtures):
    def test_report_shows_response_speed(self):
        fast, slow = self.lead(), self.lead()
        self.lead()  # без ответа
        now = timezone.now()
        Lead.objects.filter(pk=fast.pk).update(
            first_response_at=fast.created_at + timedelta(minutes=5)
        )
        Lead.objects.filter(pk=slow.pk).update(
            first_response_at=slow.created_at + timedelta(minutes=45)
        )
        day = now.date().isoformat()
        data = self.client.get(
            f"/api/{self.url('analytics')}/?from={day}&to={day}&tz=UTC"
        ).json()["response"]
        self.assertEqual(
            data,
            {
                "responded": 2,
                "waiting": 1,
                "median_minutes": 25,
                "within_target": 0.5,
                "target_minutes": 15,
            },
        )


@skipUnless(
    connection.vendor == "postgresql",
    "Конкурентные транзакции проверяются на PostgreSQL",
)
class IntakeConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="owner@intake.test", name="Владелец", password="Sales-River-5748!"
        )
        self.org = Organization.objects.create(name="Центр")
        Branch.objects.create(organization=self.org, name="Основной")
        prepare_company(self.org)
        self.owner_member = Membership.objects.create(
            user=self.owner, organization=self.org, role="owner"
        )
        self.managers = [
            Membership.objects.create(
                user=User.objects.create_user(
                    email=f"m{n}@intake.test",
                    name=f"М{n}",
                    password="Sales-River-5748!",
                ),
                organization=self.org,
                role="manager",
            )
            for n in range(2)
        ]

    def parallel(self, action):
        barrier = Barrier(2)

        def run(n):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action(n)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, range(2)))

    def test_parallel_inquiries_go_to_different_managers(self):
        rule = DistributionRule.objects.create(
            organization=self.org, mode=DistributionRule.Mode.ROUND_ROBIN
        )
        rule.participants.set(self.managers)
        leads = self.parallel(
            lambda n: services.take_inquiry(
                self.owner,
                self.org.id,
                {
                    "phone": f"+7701000000{n}",
                    "caller_name": "Звонящий",
                    "assignee": "auto",
                },
            )
        )
        self.assertEqual(
            {lead.assignee_id for lead in leads}, {m.pk for m in self.managers}
        )

    def test_parallel_duplicate_submissions_create_one_lead(self):
        form = forms.create_form(self.owner, self.org.id, {"name": "Сайт"})
        results = self.parallel(
            lambda n: forms.submit(
                form.public_key, {"name": "Посетитель", "phone": "+77050000055"}
            )
        )
        self.assertEqual(sorted(created for _, created in results), [False, True])
        self.assertEqual(Lead.objects.count(), 1)
