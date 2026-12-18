from datetime import timedelta
from importlib import import_module
from unittest.mock import patch

from django.apps import apps
from django.utils import timezone

from crm.models import Branch, FollowUpTask, Lead, LeadActivity, ShiftTransfer
from crm.tests.test_sales import SalesFixtures


class WorkflowTests(SalesFixtures):
    def get(self, tail, **params):
        response = self.client.get(f"/api/{self.url(tail)}/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def update(self, lead, **fields):
        lead.refresh_from_db()
        return self.post(
            self.url(f"leads/{lead.id}"), {"version": lead.version, **fields}
        )

    def test_contact_settings_and_default_form(self):
        data = dict(
            caller_name="Тест",
            phone="87000000009",
            relationship="Мать",
            language="kk",
            preferred_channel="whatsapp",
            contact_target="caller",
            contact_hours="после 18",
        )
        result = self.post(self.url("inquiries"), data)
        self.assertEqual(result.status_code, 201, result.content)
        item = result.json()
        self.assertEqual(item["caller_phone"], data["phone"])
        self.assertEqual(item["phone"], "")
        self.assertEqual(item["language"], "kk")
        lead = Lead.objects.get(pk=item["id"])
        self.assertEqual(self.update(lead, language="bad").status_code, 400)
        self.assertEqual(self.update(lead, caller_id="").status_code, 400)
        self.assertEqual(
            self.update(
                lead, language="", preferred_channel="", contact_target=""
            ).status_code,
            200,
        )
        self.assertEqual(self.update(lead, contact_target="none").status_code, 200)
        self.assertEqual(
            self.post(
                self.url(f"leads/{lead.pk}/calls"), {"outcome": "busy"}
            ).status_code,
            409,
        )

    def test_deferred_due_and_early_message(self):
        lead = self.lead()
        now = timezone.now()
        self.assertEqual(self.update(lead, queue="deferred").status_code, 400)
        self.assertEqual(
            self.update(
                lead, queue="deferred", next_contact_at=now.isoformat()
            ).status_code,
            400,
        )
        due = now + timedelta(days=2)
        self.assertEqual(
            self.update(
                lead, queue="deferred", next_contact_at=due.isoformat()
            ).status_code,
            200,
        )
        self.assertEqual(self.get("leads", scope="deferred")["total"], 1)
        self.assertEqual(self.get("leads", scope="open")["total"], 0)
        self.assertEqual(self.get("inbox")["total"], 0)
        with patch("django.utils.timezone.now", return_value=due):
            self.client.force_login(self.owner)
            self.assertEqual(self.get("leads", scope="deferred")["total"], 0)
            self.assertEqual(self.get("leads", scope="open")["total"], 1)
            self.assertEqual(self.get("contacts-due")["total"], 1)
        lead.refresh_from_db()
        lead.message_received(now)
        lead.save()
        self.assertEqual(self.get("inbox")["total"], 1)
        self.assertEqual(self.update(lead, queue="deferred").status_code, 409)

    def test_waiting_by_destination_and_admission(self):
        lead = self.lead()
        other = Branch.objects.create(organization=self.org, name="Второй")
        self.assertEqual(
            self.update(
                lead, queue="waiting", waiting_branch_id=str(self.foreign_branch.pk)
            ).status_code,
            400,
        )
        self.assertEqual(
            self.update(
                lead, queue="waiting", waiting_branch_id=str(other.pk)
            ).status_code,
            200,
        )
        self.assertEqual(
            self.get("leads", scope="waiting", branch=other.pk)["total"], 1
        )
        self.assertEqual(
            self.get("leads", scope="waiting", branch=self.branch.pk)["total"], 0
        )
        self.assertEqual(self.get("leads", scope="open")["total"], 0)
        self.assertEqual(
            self.update(lead, stage=self.stage("Поступил")).status_code, 200
        )
        self.assertEqual(self.get("leads", scope="waiting")["total"], 0)
        self.assertEqual(self.get("leads", scope="archive")["total"], 1)

    def offer(self, recipient=None):
        return self.post(
            self.url("shifts"),
            {
                "branch_id": str(self.branch.pk),
                "recipient_id": str((recipient or self.member).pk),
            },
        )

    def test_accept_only_snapshot_and_own_branch(self):
        own = self.lead(assignee_id=str(self.owner_member.pk))
        closed = self.lead(assignee_id=str(self.owner_member.pk))
        task = FollowUpTask.objects.create(
            lead=own, due_at=timezone.now(), title="Тест"
        )
        self.assertEqual(self.offer(self.foreign_member).status_code, 400)
        self.assertEqual(self.offer().json()["count"], 2)
        self.assertEqual(self.offer().status_code, 409)
        shift = ShiftTransfer.objects.get()
        new = self.lead(assignee_id=str(self.owner_member.pk))
        self.update(closed, stage=self.stage("Поступил"))
        path = self.url(f"shifts/{shift.pk}")
        self.assertEqual(self.post(path, {"action": "accept"}).status_code, 403)
        self.client.force_login(self.manager)
        self.assertEqual(self.get("leads")["total"], 0)
        self.assertNotIn("lead_ids", self.get("shifts")["pending"][0])
        self.assertEqual(self.post(path, {"action": "accept"}).json()["count"], 1)
        self.assertEqual(self.post(path, {"action": "accept"}).status_code, 409)
        self.assertEqual(self.get("tasks")["items"][0]["id"], str(task.pk))
        self.assertEqual(self.get("leads")["total"], 1)
        self.assertTrue(
            LeadActivity.objects.filter(lead=own, text__contains="Смена").exists()
        )
        self.assertEqual(
            Lead.objects.filter(
                pk__in=[new.pk, closed.pk], assignee=self.owner_member
            ).count(),
            2,
        )

    def test_cancel_decline_branch_change_and_expiry(self):
        own = self.lead(assignee_id=str(self.owner_member.pk))
        self.offer()
        shift = ShiftTransfer.objects.get()
        self.assertEqual(
            self.post(self.url(f"shifts/{shift.pk}"), {"action": "cancel"}).status_code,
            200,
        )
        self.offer()
        shift = ShiftTransfer.objects.get(status="pending")
        self.member.branch = Branch.objects.create(organization=self.org, name="Второй")
        self.member.save()
        self.client.force_login(self.manager)
        self.assertEqual(
            self.post(self.url(f"shifts/{shift.pk}"), {"action": "accept"}).status_code,
            409,
        )
        self.assertEqual(
            self.post(
                self.url(f"shifts/{shift.pk}"), {"action": "decline"}
            ).status_code,
            200,
        )
        self.member.branch = None
        self.member.save()
        self.client.force_login(self.owner)
        self.offer()
        with patch(
            "django.utils.timezone.now",
            return_value=timezone.now() + timedelta(hours=13),
        ):
            self.client.force_login(self.owner)
            self.assertEqual(self.get("shifts")["pending"], [])
            self.assertEqual(self.offer().status_code, 201)
        own.refresh_from_db()
        self.assertEqual(own.assignee, self.owner_member)

    def test_due_contact_survives_edit(self):
        due = timezone.now() - timedelta(hours=1)
        lead = self.lead()
        Lead.objects.filter(pk=lead.pk).update(deferred_until=due, next_contact_at=due)
        self.assertEqual(
            self.update(lead, queue="open", language="kk").status_code, 200
        )
        lead.refresh_from_db()
        self.assertEqual(lead.next_contact_at, due)
        self.assertIsNone(lead.deferred_until)

    def test_pipeline_migration_preserves_history_and_custom_stages(self):
        simplify = import_module("crm.migrations.0026_short_pipeline").simplify
        for org in (self.org, self.foreign):
            stages = org.pipeline_stages
            stages.filter(name="Связались").update(name="Консультация")
            stages.filter(name="Согласовали поступление").update(name="Мотивация")
            stages.filter(kind="admitted").update(position=5)
            stages.filter(kind="refused").update(position=6)
            stages.create(name="Выезд", position=3)
            stages.create(name="Детокс" if org == self.org else "Свой этап", position=4)
        lead = self.lead()
        self.assertEqual(
            self.update(lead, stage=self.stage("Консультация")).status_code, 200
        )
        lead.refresh_from_db()
        previous = lead.stage
        simplify(apps, None)
        simplify(apps, None)
        lead.refresh_from_db()
        self.assertEqual(lead.stage.name, "Связались")
        self.assertTrue(lead.stage_changes.filter(to_stage=previous).exists())
        self.assertEqual(
            lead.stage_changes.filter(actor=None, from_stage=previous).count(), 1
        )
        self.assertEqual(self.org.pipeline_stages.filter(is_active=True).count(), 5)
        self.assertEqual(self.foreign.pipeline_stages.filter(is_active=True).count(), 7)
