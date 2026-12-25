import hmac
import json
import time
import uuid
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TransactionTestCase, override_settings

from crm.assistant import credits, services, worker
from crm.assistant.models import AssistantRun, AssistantSettings, UsageAttempt
from crm.assistant.providers import ProviderError
from crm.core.errors import ApiError
from crm.tests.test_assistant import (
    AssistantFixtures,
    FakeKit,
    FakeModel,
    FakeTranscriber,
)


@override_settings(
    CRM_AI={
        "provider": "openai",
        "model": "fake-model",
        "api_key": "synthetic",
        "transcribe_model": "fake-whisper",
    }
)
class Costs(AssistantFixtures):
    def setUp(self):
        super().setUp()
        self.enable(allow_external=True)
        AssistantSettings.objects.update(
            features={
                "call": True,
                "report": True,
                "translate": True,
                "summary": True,
                "quality": True,
            }
        )
        self.policy = dict(
            valid_until="2099-01-01",
            fx=500,
            net_credit=2500000,
            day_cap=100000000,
            company_day=90000000,
            dialog_day=80000000,
            parallel=3,
            multiplier=3,
            call_cap=50000000,
            rates={
                "openai/fake-model": {
                    "input": 250000,
                    "cached": 25000,
                    "output": 2000000,
                    "max_input": 16000,
                }
            },
            minutes={"fake-whisper": 6000},
            organizations={
                str(self.org.pk): [
                    "call",
                    "analysis",
                    "report",
                    "translate",
                    "quality",
                    "summary",
                ]
            },
        )
        self.config = self.settings(AI_POLICY=json.dumps(self.policy))
        self.config.enable()
        self.addCleanup(self.config.disable)
        credits.fund(self.org.pk, 1000, "one", 250000)
        self.model = FakeModel()
        self.model.usage = (2000, 1000, 300)
        self.model.request_id = "secret_request_id"
        self.url_usage = "/api/" + self.url("assistant/usage") + "/"

    def analyze(self, operation=None):
        return self.post(
            self.url(f"leads/{self.lead_record.id}/assistant/analyze"),
            {"credits": 5, "operation": operation or str(uuid.uuid4())},
        )

    def test_background_meter(self):
        from crm.tests.test_auto_assistant import incoming

        self.policy["organizations"][str(self.org.pk)].extend(
            ["background", "knowledge"]
        )
        AssistantSettings.objects.update(
            features={"background": True, "knowledge": True},
            feature_limits={"background": 5},
            knowledge=[dict(title="Зависимость", text="Материал центра", branch_id="")],
        )
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            incoming(self.lead_record)
            worker.process_all(FakeKit(self.model))
            row = UsageAttempt.objects.get()
            self.assertEqual(row.cost, 437500)
            self.assertEqual(row.run.kind, "background")
            self.assertIn("Материал центра", self.model.prompts[0])
            self.assertEqual(
                list(row.run.entries.order_by("id").values_list("amount", flat=True)),
                [-5, 0, 4],
            )
            incoming(self.lead())
            worker.process_all(FakeKit(self.model))
            self.assertEqual(len(self.model.prompts), 1)
            self.assertEqual(AssistantRun.objects.count(), 1)

    def test_external_analysis_needs_real_payment_even_with_trial_budget(self):
        from crm.assistant.models import CreditEntry

        CreditEntry.objects.filter(kind="fund").delete()
        self.policy["trial_cap"] = 100000000
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            self.assertEqual(self.analyze().status_code, 409)
        self.assertFalse(AssistantRun.objects.exists())

    def test_background_trial_refused(self):
        from crm.assistant.models import CreditEntry
        from crm.tests.test_auto_assistant import incoming

        CreditEntry.objects.filter(kind="fund").delete()
        self.policy["trial_cap"] = 100000000
        self.policy["organizations"][str(self.org.pk)].append("background")
        AssistantSettings.objects.update(
            features={"background": True}, feature_limits={"background": 20}
        )
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            incoming(self.lead_record)
            worker.process_all(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertFalse(AssistantRun.objects.exists())

    def test_rotation(self):
        from crm.assistant.worker import queue
        from crm.core.outbox import rotate_companies

        for org in (self.org, self.foreign):
            for i in range(3):
                AssistantRun.objects.create(
                    organization=org, requested_by=self.owner, kind="summary"
                )
        with rotate_companies({AssistantRun: "organization_id"}):
            ids = [queue.claim().organization_id for _ in range(6)]
        self.assertNotEqual(ids[0], ids[1])
        self.assertEqual(ids, ids[:2] * 3)

    def test_price_confirmation(self):
        self.assertEqual(super().analyze().status_code, 409)
        self.assertFalse(AssistantRun.objects.exists())

    def test_provider_csv(self):
        from datetime import timedelta
        from tempfile import NamedTemporaryFile

        from django.core.management.base import CommandError
        from django.utils import timezone

        from crm.assistant.models import AIControl

        self.analyze()
        worker.process_one(FakeKit(self.model))
        day = timezone.localdate() - timedelta(days=1)
        UsageAttempt.objects.update(day=day)
        with NamedTemporaryFile(mode="w") as f:
            f.write("request,cost\nsecret_request_id,437500\n")
            f.flush()
            call_command("reconcile_ai", day.isoformat(), f.name)
            f.write("unexpected,1\n")
            f.flush()
            with self.assertRaises(CommandError):
                call_command("reconcile_ai", day.isoformat(), f.name)
        self.assertTrue(AIControl.objects.get().stopped)

    def test_scrub_only_closed_history(self):
        from datetime import timedelta
        from io import StringIO

        from django.utils import timezone

        self.analyze()
        worker.process_one(FakeKit(self.model))

        def scrub(*flags):
            call_command(
                "scrub_history", str(self.org.pk), "90", *flags, stdout=StringIO()
            )
            return AssistantRun.objects.get().result

        old = timezone.now() - timedelta(days=100)
        AssistantRun.objects.update(finished_at=old)
        lead = self.lead_record
        type(lead).objects.filter(pk=lead.pk).update(updated_at=old)
        self.assertTrue(scrub("--apply"))
        type(lead).objects.filter(pk=lead.pk).update(
            stage=self.org.pipeline_stages.filter(kind="refused").first()
        )
        self.assertTrue(scrub())
        self.assertFalse(scrub("--apply"))
        self.assertEqual(UsageAttempt.objects.get().cost, 437500)

    def test_package_floor(self):
        with self.assertRaises(ApiError):
            credits.fund(self.org.pk, 1000, "small", 249999)

    def test_audio_validation(self):
        import io
        import wave

        from crm.assistant.audio import normalize

        buf = io.BytesIO()
        with wave.open(buf, "wb") as stream:
            stream.setparams((1, 2, 8000, 0, "NONE", ""))
            stream.writeframes(bytes(16002))
        self.assertEqual(normalize(buf.getvalue())[1], 2)
        with self.assertRaises(ApiError):
            normalize(b"not audio")

    def test_actual_model_change(self):
        self.model.actual_model = "unpriced"
        self.assertEqual(self.analyze().status_code, 201)
        worker.process_one(FakeKit(self.model))
        self.assertEqual(UsageAttempt.objects.get().state, "unknown")

    def test_daily_guard(self):
        with self.settings(AI_POLICY=json.dumps(dict(self.policy, day_cap=1))):
            self.assertEqual(self.analyze().status_code, 201)
            worker.process_one(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertFalse(UsageAttempt.objects.exists())

    def test_no_duplicate_funding(self):
        with self.assertRaises(ApiError):
            credits.fund(self.foreign.pk, 1000, "one")

    def test_success_and_journal(self):
        self.assertEqual(self.analyze().status_code, 201)
        worker.process_one(FakeKit(self.model))
        row = UsageAttempt.objects.get()
        self.assertEqual(row.cost, 437500)
        self.assertEqual(row.ceiling, 3800000)
        response = self.client.get(self.url_usage)
        totals = response.json()["totals"]
        self.assertEqual(
            (totals["input_tokens"], totals["cached_tokens"], totals["output_tokens"]),
            (2000, 1000, 300),
        )
        self.assertEqual(
            (totals["spent"], totals["held"], totals["returned"]), (1, 0, 4)
        )
        for text in ("secret_request_id", "437500", "Тестовая Мать"):
            self.assertNotIn(text, response.content.decode())
        self.assertEqual(
            self.client.get(self.url_usage, {"kind": "call"}).json()["count"], 0
        )
        self.assertEqual(
            self.client.get(
                self.url_usage.replace(str(self.org.pk), str(self.foreign.pk))
            ).json()["count"],
            0,
        )
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(self.url_usage).status_code, 403)
        self.member.role = "lead"
        self.member.save()
        self.assertEqual(self.client.get(self.url_usage).status_code, 200)

    def test_unknown_holds_until_reconciliation(self):
        self.analyze()
        kit = FakeKit(FakeModel(error=ProviderError("connection", True)))
        worker.process_all(kit)
        row = UsageAttempt.objects.get()
        self.assertEqual(row.state, "unknown")
        self.assertEqual(len(kit.model.prompts), 1)
        self.assertEqual(self.client.get(self.url_usage).json()["totals"]["held"], 5)
        self.analyze()
        worker.process_one(kit)
        self.assertEqual(len(kit.model.prompts), 1)
        call_command(
            "ai_control", "resolve", attempt=row.pk, cost=0, evidence="invoice-zero"
        )
        waiting = AssistantRun.objects.get(status="retry")
        self.assertEqual(waiting.last_error, "reconciliation")
        self.assertEqual(
            credits.snapshot(self.org.pk, self.owner.pk)["balance"],
            1100 - waiting.credits,
        )

    def test_zero_stop_and_price_change(self):
        for case in [
            "zero",
            "stop",
            "day_cap",
            "company_day",
            "dialog_day",
            "unknown_price",
            "feature",
        ]:
            with self.subTest(case=case):
                AssistantSettings.objects.update(company_limit=100, feature_limits={})
                self.analyze()
                if case == "stop":
                    call_command("ai_control", "stop")
                if case == "zero":
                    AssistantSettings.objects.update(company_limit=0)
                if case == "feature":
                    AssistantSettings.objects.update(feature_limits={"analysis": 0})
                policy = self.policy.copy()
                if case in ("day_cap", "company_day", "dialog_day"):
                    policy[case] = 1
                if case == "unknown_price":
                    policy["rates"] = {}
                with self.settings(AI_POLICY=json.dumps(policy)):
                    worker.process_one(FakeKit(self.model))
                call_command("ai_control", "resume")
                self.assertFalse(self.model.prompts)

    def test_speech_checkpoint_survives_restart(self):
        from datetime import timedelta

        from django.utils import timezone

        from crm.assistant import billing

        speech = FakeTranscriber()
        kit = FakeKit(self.model, speech)
        with patch("crm.assistant.audio.normalize", return_value=(b"normalized", 61)):
            services.request_call_analysis(
                self.owner,
                self.org.pk,
                self.lead_record.pk,
                SimpleUploadedFile("call.wav", b"audio"),
                operation=uuid.uuid4(),
                quote=12,
            )
        begin = billing.begin

        def busy(run, stage, model):
            if stage == "text":
                raise billing.Waiting()
            return begin(run, stage, model)

        with patch.object(billing, "begin", busy):
            worker.process_one(kit)
        job = AssistantRun.objects.get()
        self.assertEqual(job.status, "retry")
        self.assertTrue(job.checkpoint)
        self.assertFalse(job.audio)
        AssistantRun.objects.update(next_attempt_at=timezone.now())
        worker.queue.claim()
        AssistantRun.objects.update(lease_until=timezone.now() - timedelta(seconds=1))
        worker.process_one(kit)
        job.refresh_from_db()
        self.assertEqual(job.status, "done", job.last_error)
        self.assertEqual(len(speech.received), 1)
        self.assertFalse(job.checkpoint)
        self.assertEqual(job.usage.count(), 2)

    def test_paid_call_does_not_repeat_after_invalid_output(self):
        speech = FakeTranscriber()
        kit = FakeKit(self.model, speech)
        self.model.error = ProviderError("invalid_json", True)
        with patch("crm.assistant.audio.normalize", return_value=(b"normalized", 61)):
            self.assertEqual(self.upload().status_code, 409)
            with self.assertRaises(ApiError):
                services.request_call_analysis(
                    self.owner,
                    self.org.id,
                    self.lead_record.id,
                    SimpleUploadedFile("call.wav", b"audio"),
                    operation=uuid.uuid4(),
                )
            self.assertFalse(UsageAttempt.objects.exists())
            services.request_call_analysis(
                self.owner,
                self.org.id,
                self.lead_record.id,
                SimpleUploadedFile("call.wav", b"audio"),
                operation=uuid.uuid4(),
                quote=12,
            )
        worker.process_all(kit)
        self.assertEqual(len(speech.received), 1)
        self.assertEqual(len(self.model.prompts), 1)
        self.assertEqual(UsageAttempt.objects.count(), 2)
        self.assertEqual(AssistantRun.objects.get().status, "failed")
        self.assertEqual(self.client.get(self.url_usage).json()["totals"]["spent"], 8)

    def test_signed_main_report(self):
        key = "x" * 36
        config = json.dumps({str(self.org.pk): dict(key=key, actor=str(self.owner.pk))})
        payload = json.dumps(
            dict(
                kind="report",
                operation=str(uuid.uuid4()),
                prompt=json.dumps(
                    dict(
                        resident={"days_in_rehab": 2},
                        reports={},
                        task_count=0,
                        session_count=0,
                    )
                ),
                projection="metrics-v1",
            )
        ).encode()
        stamp = str(int(time.time()))
        sig = hmac.digest(
            key.encode(), f"{self.org.pk}.{stamp}.".encode() + payload, "sha256"
        ).hex()

        def post(signature):
            return self.client.post(
                "/api/assistant/reports/webhook/",
                data=payload,
                content_type="application/json",
                HTTP_X_CENTER=str(self.org.pk),
                HTTP_X_TIME=stamp,
                HTTP_X_SIGNATURE=signature,
            )

        with (
            self.settings(AI_BRIDGE_KEYS=config),
            patch(
                "crm.assistant.factory.OpenAIKit.text_model", return_value=self.model
            ),
        ):
            self.assertEqual(post("bad").status_code, 403)
            self.assertEqual(post(sig).status_code, 200)
            self.assertEqual(post(sig).status_code, 409)
        self.assertEqual(len(self.model.prompts), 1)
        self.assertEqual(UsageAttempt.objects.get().run.kind, "report")


@override_settings(
    CRM_AI={"provider": "openai", "model": "fake-model", "api_key": "synthetic"}
)
class FinancialRace(TransactionTestCase):
    def test_all_worker_queries(self):
        call_command("run_worker", "--once")

    def test_only_one_center_takes_last_budget(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.db import connection, connections

        from crm.assistant import billing, bridge
        from crm.models import Organization, User

        if connection.vendor != "postgresql":
            self.skipTest("Нужны блокировки PostgreSQL")
        user = User.objects.create_user(email="synthetic@local.test", name="Тест")
        orgs = [Organization.objects.create(name=str(i)) for i in range(6)]
        policy = dict(
            valid_until="2099-01-01",
            fx=500,
            net_credit=2500000,
            day_cap=3800000,
            company_day=3800000,
            dialog_day=3800000,
            parallel=10,
            multiplier=3,
            call_cap=3800000,
            rates={
                "openai/fake-model": {
                    "input": 250000,
                    "output": 2000000,
                    "max_input": 16000,
                }
            },
            organizations={str(o.pk): ["report"] for o in orgs},
        )
        gate = Barrier(len(orgs))

        def claim(job):
            try:
                gate.wait(timeout=10)
                billing.begin(job, "text", "fake-model")
                return True
            except ApiError:
                return False
            finally:
                connections.close_all()

        with self.settings(AI_POLICY=json.dumps(policy)):
            jobs = []
            for org in orgs:
                AssistantSettings.objects.create(
                    organization=org, allow_external=True, features={"report": True}
                )
                credits.fund(org.pk, 1000, str(org.pk), 250000)
                jobs.append(
                    bridge.reserve(
                        org.pk, user, services.configured_kit(), "report", uuid.uuid4()
                    )
                )
            with ThreadPoolExecutor(max_workers=len(orgs)) as pool:
                self.assertEqual(sum(pool.map(claim, jobs)), 1)
        self.assertEqual(UsageAttempt.objects.count(), 1)
