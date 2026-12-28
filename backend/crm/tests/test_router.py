import json
import os
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.test import override_settings

from crm.assistant import billing, credits, router, services, worker
from crm.assistant.models import AssistantRun, UsageAttempt
from crm.core.errors import ApiError
from crm.models import User
from crm.tests.test_assistant import AssistantFixtures, FakeKit, FakeModel


@override_settings(CRM_AI={})
class Routes(AssistantFixtures):
    def setUp(self):
        super().setUp()
        self.enable()
        self.admin = User.objects.create_superuser(
            email="router@example.test", name="Админ", password="Long-test-only-2090"
        )
        self.path = f"/api/platform/companies/{self.org.pk}/ai-router/"
        self.profiles = {
            "gpu": {"provider": "ollama", "model": "fake-model"},
            "cloud": {
                "provider": "openai",
                "model": "other",
                "api_key_env": "CRM_AI_TEST_KEY",
            },
        }
        rates = dict(input=250000, cached=25000, output=2000000, max_input=16000)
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
                "openai/other": dict(rates, output=4000000),
                "ollama/fake-model": rates,
            },
            profiles={
                k: dict(parallel=2, day_cap=90000000, month_cap=100000000)
                for k in self.profiles
            },
            organizations={
                str(self.org.pk): ["analysis", "quality", "draft", "background"]
            },
        )
        env = patch.dict(os.environ, CRM_AI_TEST_KEY="test-secret-string")
        env.start()
        self.addCleanup(env.stop)
        config = self.settings(
            AI_PROFILES=json.dumps(self.profiles), AI_POLICY=json.dumps(self.policy)
        )
        config.enable()
        self.addCleanup(config.disable)
        self.config = dict(
            version=0,
            default="gpu",
            overrides=dict(draft="cloud"),
            limits={"company": 30, "analysis": 15},
            stop=False,
        )
        self.model = FakeModel()
        self.model.usage = (2000, 1000, 300)

    def save(self, **changes):
        self.client.force_login(self.admin)
        result = self.client.post(
            self.path, {**self.config, **changes}, content_type="application/json"
        )
        if result.status_code == 200:
            self.config = result.json()["config"]
        return result

    def reserve(self, op=None, quote=5):
        return services.request_analysis(
            self.owner,
            self.org.pk,
            self.lead_record.pk,
            quote=quote,
            operation=op or uuid4(),
        )

    def start(self):
        self.assertEqual(self.save().status_code, 200)
        credits.fund(self.org.pk, 1000, "payment", 250000)

    def test_access_catalog_version(self):
        self.assertEqual(self.client.get(self.path).status_code, 403)
        response = self.save()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn(b"test-secret", response.content)
        self.assertNotIn(b"CRM_AI_TEST_KEY", response.content)
        self.assertEqual(self.save(version=0).status_code, 409)
        self.assertEqual(self.save(default="invented").status_code, 400)
        self.assertEqual(self.save(overrides={"call": "gpu"}).status_code, 400)
        self.assertEqual(self.save(limits={"analysis": True}).status_code, 400)
        self.assertEqual(self.save(overrides={"fill": "gpu"}).status_code, 400)
        self.assertEqual(services.availability(self.org.pk).kit.name, "ollama")
        self.assertEqual(services.availability(self.org.pk, "draft").kit.name, "openai")
        self.assertIsNone(services.availability(self.foreign.pk).kit)
        self.assertTrue(
            self.org.audit_events.filter(action="assistant.routing").exists()
        )

    def test_metered_local_no_trial_or_quote_bypass(self):
        self.save()
        with self.assertRaises(ApiError):
            self.reserve()
        self.assertFalse(AssistantRun.objects.exists())
        credits.fund(self.org.pk, 1000, "payment", 250000)
        for price in [None, 1, True]:
            with self.assertRaises(ApiError):
                self.reserve(quote=price)
        self.assertFalse(AssistantRun.objects.exists())

    def test_pinned_and_consent(self):
        self.start()
        op = uuid4()
        job = self.reserve(op)
        self.assertEqual(job.pricing["profile"], "gpu")
        self.assertEqual(self.save(default="cloud").status_code, 200)
        self.assertFalse(services.availability(self.org.pk).analysis)
        with self.assertRaises(ApiError):
            self.reserve(quote=7)
        worker.process_one(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertFalse(UsageAttempt.objects.exists())
        job.refresh_from_db()
        self.assertEqual(job.status, "failed")
        self.assertEqual(
            credits.snapshot(self.org.pk, self.owner.pk)["used"]["company"], 0
        )
        self.enable(True)
        self.assertEqual(self.reserve(op).pk, job.pk)
        self.assertEqual(self.reserve(quote=7).pricing["profile"], "cloud")

    def test_operator_cap_and_stop(self):
        self.start()
        self.save(limits={"company": 4})
        with self.assertRaises(ApiError):
            self.reserve()
        self.save(limits={"analysis": 5})
        job = self.reserve()
        self.save(limits={"analysis": 0})
        worker.process_all(FakeKit(self.model))
        self.assertEqual(job.entries.get(kind="return").amount, 5)
        self.save(limits={})
        self.reserve()
        self.save(stop=True)
        self.save(stop=False)
        worker.process_all(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertFalse(UsageAttempt.objects.exists())

    def test_no_fallback_after_replacement(self):
        self.start()
        self.reserve()
        self.profiles["gpu"]["base_url"] = "http://localhost:8001/v1"
        with self.settings(AI_PROFILES=json.dumps(self.profiles)):
            worker.process_all(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertEqual(AssistantRun.objects.get().status, "failed")

    def test_global_profile_exposure(self):
        self.start()
        self.policy["profiles"]["gpu"]["month_cap"] = 3800000
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            self.reserve()
            worker.process_all(FakeKit(self.model))
            self.reserve()
            worker.process_all(FakeKit(self.model))
            self.assertEqual(len(self.model.prompts), 1)
            self.assertEqual(UsageAttempt.objects.count(), 1)
        self.policy["profiles"]["gpu"]["stop"] = True
        with (
            self.settings(AI_POLICY=json.dumps(self.policy)),
            self.assertRaises(ApiError),
        ):
            billing.price(router.profile("gpu"), "analysis")

    def test_route_selects_real_adapter_with_mock_transport(self):
        from crm.assistant.factory import OllamaKit, OpenAIKit

        self.start()
        self.reserve()
        self.enable(True)
        with (
            patch.object(OllamaKit, "text_model", return_value=self.model) as gpu,
            patch.object(OpenAIKit, "text_model", return_value=self.model) as cloud,
        ):
            worker.process_one()
            gpu.assert_called_once()
            self.save(default="cloud")
            cloud.assert_not_called()
            self.model.model = "other"
            self.reserve(quote=7)
            worker.process_one()
            cloud.assert_called_once()
        self.assertCountEqual(
            UsageAttempt.objects.values_list("profile", flat=True), ["gpu", "cloud"]
        )

    def test_policy_revocation_and_rate_change(self):
        self.start()
        self.reserve()
        self.policy["rates"]["ollama/fake-model"]["input"] += 1
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            worker.process_all(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertEqual(
            credits.snapshot(self.org.pk, self.owner.pk)["used"]["company"], 0
        )
        self.policy["organizations"][str(self.org.pk)] = []
        with (
            self.settings(AI_POLICY=json.dumps(self.policy)),
            self.assertRaises(ApiError),
        ):
            self.reserve()

    def test_day_limit_and_missing_profile_caps(self):
        self.start()
        self.policy["profiles"]["gpu"]["day_cap"] = 3799999
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            self.reserve()
            worker.process_all(FakeKit(self.model))
            self.assertFalse(self.model.prompts)
            self.assertFalse(UsageAttempt.objects.exists())
        del self.policy["profiles"]["gpu"]
        with (
            self.settings(AI_POLICY=json.dumps(self.policy)),
            self.assertRaises(ApiError),
        ):
            self.reserve()

    def test_pending_takes_parallel_slot(self):
        self.start()
        self.policy["profiles"]["gpu"]["parallel"] = 1
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            self.reserve()
            first = worker.queue.claim()
            billing.begin(first, "text", "fake-model")
            services.request_analysis(
                self.owner, self.org.pk, self.lead().pk, quote=5, operation=uuid4()
            )
            worker.process_one(FakeKit(self.model))
            self.assertFalse(self.model.prompts)
            self.assertEqual(UsageAttempt.objects.count(), 1)

    def test_commercial_mode_requires_catalog(self):
        from crm.tests.test_assistant import OLLAMA

        with (
            self.settings(AI_COMMERCIAL=True, AI_PROFILES="{}", CRM_AI=OLLAMA),
            self.assertRaises(ApiError),
        ):
            billing.price(router.profile("system"), "analysis")

    def test_expired_wait_refunds_without_usage(self):
        from datetime import timedelta

        from django.utils import timezone

        self.start()
        job = self.reserve()
        AssistantRun.objects.filter(pk=job.pk).update(
            status="retry",
            last_error="capacity",
            created_at=timezone.now() - timedelta(hours=1),
        )
        worker.process_one(FakeKit(self.model))
        job.refresh_from_db()
        self.assertEqual(job.last_error, "wait_expired")
        self.assertEqual(sum(job.entries.values_list("amount", flat=True)), 0)
        self.assertFalse(job.usage.exists())
        self.assertIsNotNone(job.finished_at)

    def test_unknown_blocks_another_profile_on_same_account(self):
        self.start()
        self.enable(True)
        for profile in self.policy["profiles"].values():
            profile.update(account="shared", bounded=True)
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            self.reserve()
            self.model.usage = None
            worker.process_one(FakeKit(self.model))
            self.assertEqual(self.save(default="cloud").status_code, 200)
            second = self.reserve(quote=7)
            self.model.model = "other"
            worker.process_one(FakeKit(self.model))
            second.refresh_from_db()
            self.assertEqual(
                (second.status, second.last_error), ("retry", "reconciliation")
            )
            self.assertFalse(second.usage.exists())
            self.assertEqual(UsageAttempt.objects.get().account, "shared")

    def test_account_csv(self):
        from datetime import timedelta
        from tempfile import NamedTemporaryFile

        from django.core.management import call_command
        from django.utils import timezone

        self.start()
        self.enable(True)
        self.model.request_id = "same"
        for name, model, price in [("gpu", "fake-model", 5), ("cloud", "other", 7)]:
            self.policy["profiles"][name].update(account=name, bounded=True)
            with self.settings(AI_POLICY=json.dumps(self.policy)):
                self.assertEqual(self.save(default=name).status_code, 200)
                self.reserve(quote=price)
                self.model.model = model
                worker.process_one(FakeKit(self.model))
        day = timezone.localdate() - timedelta(days=1)
        self.assertEqual(UsageAttempt.objects.update(day=day), 2)
        with NamedTemporaryFile(mode="w") as csv:
            csv.write("account,request,cost\n")
            for row in UsageAttempt.objects.all():
                csv.write(f"{row.account},same,{row.cost}\n")
            csv.flush()
            call_command("reconcile_ai", str(day), csv.name)

    def test_off_and_reenable_never_resurrects_job(self):
        self.start()
        self.reserve()
        self.save(overrides={"analysis": "off"})
        with self.assertRaises(ApiError):
            self.reserve()
        self.save(overrides={})
        worker.process_all(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertEqual(
            AssistantRun.objects.get().entries.get(kind="return").amount, 5
        )

    def test_openai_presets_and_net_revenue(self):
        from crm.assistant.catalog import OPENAI

        for i, name in enumerate(OPENAI):
            key = f"model{i}"
            self.profiles[key] = {"preset": name, "api_key_env": "CRM_AI_TEST_KEY"}
            self.policy["profiles"][key] = dict(
                self.policy["profiles"]["gpu"], rate="openai-standard"
            )
        self.policy["call_cap"] = 80_000_000
        with self.settings(
            AI_PROFILES=json.dumps(self.profiles), AI_POLICY=json.dumps(self.policy)
        ):
            response = self.save(default="model1")
            self.assertEqual(response.status_code, 200, response.content)
            self.assertNotIn(b"test-secret", response.content)
            profiles = {item["id"]: item for item in response.json()["profiles"]}
            for i, spec in enumerate(OPENAI.values()):
                item = profiles[f"model{i}"]
                self.assertEqual(item["model"], spec.snapshot)
                quote = item["economics"]
                example = quote["example"]
                self.assertEqual(quote["reserve"], item["prices"]["analysis"])
                self.assertGreaterEqual(example["revenue"], example["cost"] * 3)
                self.assertLess(
                    example["revenue"] - example["cost"] * 3, quote["net_credit"]
                )
            self.assertEqual(profiles["model1"]["economics"]["example"]["cost"], 625000)
            self.enable(True)
            credits.fund(self.org.pk, 1000, "package", 250000)
            job = self.reserve()
            self.model.model = OPENAI["gpt-5-mini"].snapshot
            self.model.usage = (1000, 0, 500)
            worker.process_one(FakeKit(self.model))
            self.assertEqual(job.usage.get().cost, 625000)
            self.assertEqual(job.entries.get(kind="return").amount, 4)
            today = self.client.get(self.path).json()["health"]["profiles"][0]
            self.assertEqual((today["inputs"], today["outputs"]), (1000, 500))

    def test_reject_underpriced_model_and_invalid_multiplier(self):
        self.profiles["cloud"]["model"] = "gpt-5-mini"
        self.policy["rates"]["openai/gpt-5-mini"] = dict(
            input=250000, cached=25000, output=2000000, max_input=16000
        )
        with self.settings(AI_PROFILES=json.dumps(self.profiles)):
            kit = router.profile("cloud")
            for key in ("input", "output", "cached"):
                rates = self.policy["rates"]["openai/gpt-5-mini"]
                rates[key] -= 1
                with (
                    self.settings(AI_POLICY=json.dumps(self.policy)),
                    self.assertRaises(ApiError),
                ):
                    billing.price(kit, "analysis")
                rates[key] += 1
            for change in (
                dict(multiplier=2),
                dict(fx=0),
                dict(valid_until="2000-01-01"),
                dict(net_credit=0),
            ):
                with (
                    self.settings(AI_POLICY=json.dumps({**self.policy, **change})),
                    self.assertRaises(ApiError),
                ):
                    billing.price(kit, "analysis")

    def test_profile_models_restrict_default_and_version_before_reservation(self):
        profile = self.policy["profiles"]["cloud"]
        profile["models"] = ["gpt-5.4-mini-2026-03-17"]
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            for name in ("cloud", "cloud@gpt-5-mini"):
                with self.assertRaises(ApiError):
                    billing.price(router.profile(name), "analysis")
            price = billing.price(router.profile("cloud@gpt-5.4-mini"), "analysis")
            self.assertEqual(price["model"], profile["models"][0])

    def test_whisper_price_floor_includes_version_routes(self):
        self.profiles["cloud"]["transcribe_model"] = "whisper-1"
        self.policy["minutes"] = {"whisper-1": 5999}
        with self.settings(AI_PROFILES=json.dumps(self.profiles)):
            for name in ("cloud", "cloud@gpt-5-mini"):
                kit = router.profile(name)
                with (
                    self.settings(AI_POLICY=json.dumps(self.policy)),
                    self.assertRaises(ApiError),
                ):
                    billing.price(kit, "call", 60)
            self.policy["minutes"]["whisper-1"] = 6000
            with self.settings(AI_POLICY=json.dumps(self.policy)):
                self.assertEqual(billing.price(kit, "call", 60)["audio"], 3000000)

    def test_queue_health_reports_policy_stop(self):
        for stop in (False, True):
            out = StringIO()
            with self.settings(AI_POLICY=json.dumps({"stop": stop})):
                call_command("queue_health", stdout=out)
            self.assertEqual(json.loads(out.getvalue())["ai"]["stopped"], stop)

    def test_under_reserved_job_never_reaches_provider(self):
        self.start()
        job = self.reserve()
        job.entries.filter(kind="hold").update(amount=-1)
        AssistantRun.objects.filter(pk=job.pk).update(credits=1)
        worker.process_one(FakeKit(self.model))
        self.assertFalse(self.model.prompts)
        self.assertFalse(job.usage.exists())

    def test_versions_share_connection_budget_and_pin_actual_model(self):
        self.enable(True)
        self.policy["profiles"]["cloud"]["parallel"] = 1
        with self.settings(AI_POLICY=json.dumps(self.policy)):
            result = self.save(
                default="cloud@gpt-5-mini",
                overrides={
                    "draft": "cloud@gpt-5-nano",
                    "quality": "cloud@gpt-5.4-mini",
                },
            )
            self.assertEqual(result.status_code, 200, result.content)
            options = {p["id"]: p for p in result.json()["profiles"]}
            self.assertEqual(options["cloud@gpt-5-mini"]["prices"]["analysis"], 5)
            self.assertEqual(options["cloud@gpt-5-nano"]["prices"]["draft"], 1)
            self.assertEqual(len([p for p in options if p.startswith("cloud@")]), 6)
            self.assertNotIn(b"test-secret", result.content)
            self.assertEqual(
                services.availability(self.org.pk, "draft").kit.config.model,
                "gpt-5-nano-2025-08-07",
            )
            self.assertEqual(
                services.availability(self.org.pk, "quality").kit.config.model,
                "gpt-5.4-mini-2026-03-17",
            )
            credits.fund(self.org.pk, 1000, "versions", 250000)
            job = self.reserve()
            self.assertEqual(job.pricing["route"], "cloud@gpt-5-mini")
            self.model.model = "gpt-5-mini-2025-08-07"
            worker.process_one(FakeKit(self.model))
            self.assertEqual(job.usage.get().profile, "cloud")
            self.assertEqual(job.usage.get().cost, 437500)
            self.assertEqual(self.save(default="gpu@gpt-5-mini").status_code, 400)
            self.assertEqual(self.save(default="cloud@fake").status_code, 400)

    def test_offline_versions_are_configurable_without_spending(self):
        with self.settings(AI_PROFILES="{}", CRM_AI={}, AI_POLICY="{}"):
            result = self.save(
                default="system@gpt-5-mini", overrides={"draft": "system@gpt-5-nano"}
            )
            self.assertEqual(result.status_code, 200, result.content)
            self.assertIsNone(services.availability(self.org.pk).kit)
            with self.assertRaises(ApiError):
                self.reserve()
            self.assertFalse(UsageAttempt.objects.exists())
