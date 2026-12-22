"""Наблюдения на временной БД. Запускать через manage.py test scale_probes."""

from unittest.mock import patch

from crm.assistant import billing, worker
from crm.assistant.models import UsageAttempt
from crm.channels.recovery import recover
from crm.conversations.models import Conversation
from crm.tests import test_cost_control, test_waha
from crm.tests.test_assistant import FakeKit
from django.core.management import call_command


class History(test_waha.WhatsAppTests):
    def test_qr_workspace(self):
        from types import SimpleNamespace

        from crm.conversations.tracking import lookup
        from crm.conversations.workspace import workspace
        from crm.core.errors import ApiError

        self.history_fixture()
        self.replay([self.history_message(1)])
        data = dict(source="whatsapp", external_id=test_waha.CHAT)
        info = lookup(self.owner_member, data)
        self.assertTrue(info["server"])
        self.assertFalse(info["tracked"])
        ctx = SimpleNamespace(
            member=self.owner_member, token=SimpleNamespace(workspace=True)
        )
        data["lead_id"] = info["lead"]["id"]
        with self.assertRaises(ApiError):
            workspace(ctx, data)
        data["server_chat"] = info["conversation_id"]
        self.assertEqual(workspace(ctx, data)["server_chat"], info["conversation_id"])
        self.assertEqual(Conversation.objects.count(), 1)

    def test_outgoing_only(self):
        self.history_fixture()
        self.replay([self.history_message(1, fromMe=True, source="app")])
        self.assertFalse(Conversation.objects.exists())

    def test_late_incoming(self):
        self.history_fixture()
        self.replay(
            [
                self.history_message(2, fromMe=True, source="app"),
                self.history_message(1),
            ]
        )
        lead = Conversation.objects.get().lead
        self.assertGreaterEqual(lead.first_response_at, lead.created_at)
        self.event(id="other", timestamp=self.base)
        lead.refresh_from_db()
        self.assertIsNone(lead.awaiting_reply_since)

    def test_short_history_page(self):
        self.history_fixture()
        rows = [self.history_message(i) for i in range(51)]
        with (
            patch.object(test_waha.Client, "session", return_value=self.info),
            patch.object(
                test_waha.Client,
                "history",
                side_effect=lambda a, b, o, n: rows[o : o + 25],
            ),
        ):
            recover(self.account)
        self.account.refresh_from_db()
        self.assertEqual(self.account.recovery["restored"], len(rows))
        print(
            "SHORT PAGE",
            self.account.recovery.get("restored"),
            "of",
            len(rows),
            "through",
            bool(self.account.recovery.get("through")),
            flush=True,
        )


class Pricing(test_cost_control.Costs):
    def test_unpriced(self):
        self.analyze()
        self.model.actual_model = "unpriced"
        worker.process_one(FakeKit(self.model))
        row = UsageAttempt.objects.get()
        print("UNKNOWN", row.state)
        call_command(
            "ai_control", "resolve", attempt=row.pk, cost=1, evidence="synthetic"
        )
        self.assertTrue(billing.control().stopped)

    def test_repeat_after_completion(self):
        self.assertEqual(
            self.analyze("e558bfcf-8273-49ad-924f-eb75b9e6c97e").status_code, 201
        )
        worker.process_one(FakeKit(self.model))
        self.model.request_id = "second"
        self.assertEqual(
            self.analyze("e558bfcf-8273-49ad-924f-eb75b9e6c97e").status_code, 201
        )
        worker.process_one(FakeKit(self.model))
        self.assertEqual(UsageAttempt.objects.count(), 1)
        print(
            "REPEATED ANALYSIS",
            UsageAttempt.objects.count(),
            self.client.get(self.url_usage).json()["totals"]["spent"],
            flush=True,
        )

    def test_ambiguous_resolution(self):
        from datetime import timedelta
        from tempfile import NamedTemporaryFile

        from django.core.management.base import CommandError
        from django.utils import timezone

        self.analyze()
        self.model.request_id = ""
        self.model.actual_model = "unpriced"
        worker.process_one(FakeKit(self.model))
        row = UsageAttempt.objects.get()
        yesterday = timezone.localdate() - timedelta(days=1)
        UsageAttempt.objects.update(day=yesterday)
        call_command(
            "ai_control",
            "resolve",
            attempt=row.pk,
            cost=0,
            evidence="synthetic no charge",
        )
        with NamedTemporaryFile(mode="w") as f:
            f.write("request,cost\n")
            f.flush()
            with self.assertRaises(CommandError):
                call_command("ai_control", "resume")
            call_command("reconcile_ai", yesterday, f.name)
            call_command("ai_control", "resume")
            self.assertFalse(billing.control().stopped)

    def test_report_rejects_free_text(self):
        import json

        from crm.assistant.reports import report_prompt
        from crm.core.errors import ApiError

        base = dict(
            resident={"days_in_rehab": 4}, reports={}, task_count=1, session_count=1
        )
        for field in ({"full_name": "Private"}, {"days_in_rehab": "Private"}):
            with self.assertRaises(ApiError):
                report_prompt(
                    json.dumps(dict(base, resident={**base["resident"], **field}))
                )
        with self.assertRaises(ApiError):
            report_prompt(
                json.dumps(
                    dict(
                        base,
                        reports={
                            "motivation": {
                                "scores": ["Private"],
                                "min_score": 0,
                                "max_score": 1,
                            }
                        },
                    )
                )
            )

    def test_credit_correction(self):
        self.analyze()
        worker.process_one(FakeKit(self.model))
        row = UsageAttempt.objects.get()
        call_command(
            "ai_control",
            "resolve",
            attempt=row.pk,
            cost=0,
            evidence="invoice-01",
            no_charge=True,
        )
        row.refresh_from_db()
        self.assertEqual(row.state, "no_charge")
        self.assertEqual(row.corrections[0]["previous_id"], self.model.request_id)
        self.assertEqual(self.client.get(self.url_usage).json()["totals"]["spent"], 0)
        self.assertTrue(billing.control().stopped)
