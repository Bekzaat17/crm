import json
from types import SimpleNamespace

from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from crm.assistant import worker
from crm.assistant.factory import (
    AnthropicKit,
    AssistantConfig,
    OllamaKit,
    ProviderKit,
    kit_for,
)
from crm.assistant.models import AssistantRun, AssistantSettings
from crm.assistant.providers import (
    AnthropicTextModel,
    OpenAICompatibleTextModel,
    ProviderError,
)
from crm.assistant.redaction import Redactor
from crm.models import LeadActivity
from crm.sales import services as sales
from crm.tests.test_sales import SalesFixtures

OLLAMA = dict(provider="ollama", model="test-model")
OLLAMA_WITH_SPEECH = dict(
    OLLAMA, transcribe_url="http://127.0.0.1:9/v1", transcribe_model="whisper"
)
ANTHROPIC = dict(provider="anthropic", api_key="test-key")
ANSWER = {
    "summary": "Звонила Мать, Пациент пьёт неделю.",
    "next_step": "Назначить консультацию родственников.",
    "addiction": "coffee",
    "readiness": "unaware",
    "urgent": True,
    "risks": ["Пациент против лечения", 42],
}


class FakeModel:
    model = "fake-model"

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.prompts = answer or ANSWER, error, []

    def complete_json(self, system, prompt, schema):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.answer


class FakeTranscriber:
    model = "fake-whisper"

    def __init__(self):
        self.received = []

    def transcribe(self, audio, filename):
        self.received.append((audio, filename))
        return "Мать: он снова сорвался, звоните вечером."


class FakeKit(ProviderKit):
    name, label, external = "fake", "Тестовый провайдер", False

    def __init__(self, model=None, transcriber=None):
        super().__init__(AssistantConfig())
        self.model = model or FakeModel()
        self.speech = transcriber

    def text_model(self):
        return self.model

    def transcriber(self):
        return self.speech


class AssistantFixtures(SalesFixtures):
    def setUp(self):
        super().setUp()
        self.mother = sales.create_contact(
            self.owner,
            self.org.id,
            self.client_record.id,
            {"name": "Тестовая Мать", "relationship": "Мать", "phone": "+77010000099"},
        )
        self.lead_record = self.lead(caller_id=str(self.mother.id))
        sales.add_comment(
            self.owner,
            self.org.id,
            self.lead_record.id,
            {
                "text": "Тестовая Мать просит перезвонить на +7 701 000 00 99 или mail@example.test"
            },
        )

    def enable(self, allow_external=False):
        AssistantSettings.objects.update_or_create(
            organization=self.org,
            defaults={"enabled": True, "allow_external": allow_external},
        )

    def analyze(self):
        return self.post(self.url(f"leads/{self.lead_record.id}/assistant/analyze"), {})

    def upload(self, name="call.mp3", content=b"fake-audio"):
        return self.client.post(
            f"/api/{self.url(f'leads/{self.lead_record.id}/assistant/call')}/",
            {"audio": SimpleUploadedFile(name, content, content_type="audio/mpeg")},
        )


class AvailabilityTests(AssistantFixtures):
    def test_not_configured_on_server(self):
        self.assertEqual(self.analyze().status_code, 503)

    @override_settings(CRM_AI=OLLAMA)
    def test_company_enables_assistant(self):
        self.assertEqual(self.analyze().status_code, 409)
        response = self.post(self.url("assistant"), {"enabled": True, "version": 1})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["can_analyze"])
        self.assertEqual(self.analyze().status_code, 201)

    @override_settings(CRM_AI=OLLAMA)
    def test_manager_cannot_change_settings_or_see_hidden_lead(self):
        self.enable()
        self.client.force_login(self.manager)
        response = self.post(self.url("assistant"), {"enabled": False, "version": 2})
        self.assertEqual(response.status_code, 403)
        hidden = self.lead(assignee_id=str(self.owner_member.id))
        hidden_url = self.url(f"leads/{hidden.id}/assistant/analyze")
        self.assertEqual(self.post(hidden_url, {}).status_code, 404)

    @override_settings(CRM_AI=ANTHROPIC)
    def test_external_provider_needs_consent(self):
        self.enable()
        response = self.analyze()
        self.assertEqual(response.status_code, 409)
        self.assertIn("внешний", response.json()["error"])
        self.enable(allow_external=True)
        # Согласие не заменяет тариф оператора.
        self.assertEqual(self.analyze().status_code, 409)

    @override_settings(CRM_AI=OLLAMA)
    def test_repeated_request_reuses_pending_run(self):
        self.enable()
        first, second = self.analyze().json(), self.analyze().json()
        self.assertEqual(first["id"], second["id"])


@override_settings(CRM_AI=OLLAMA)
class AnalysisTests(AssistantFixtures):
    def setUp(self):
        super().setUp()
        self.enable()

    def test_result_is_checked_and_history_is_redacted(self):
        self.analyze()
        kit = FakeKit()
        worker.process_all(kit)
        run = AssistantRun.objects.get()
        self.assertEqual(run.status, AssistantRun.Status.DONE)
        self.assertEqual(
            run.result,
            {
                "summary": ANSWER["summary"],
                "next_step": ANSWER["next_step"],
                "addiction": "",
                "readiness": "unaware",
                "urgent": True,
                "risks": ["Пациент против лечения"],
            },
        )
        prompt = kit.model.prompts[0]
        for secret in (
            "Тестовый клиент",
            "Тестовая",
            "7010000099",
            "000 00 99",
            "mail@",
        ):
            self.assertNotIn(secret, prompt)
        self.assertIn("Мать просит перезвонить на [телефон] или [почта]", prompt)
        self.assertTrue(
            LeadActivity.objects.filter(
                lead=self.lead_record, kind="assistant", text__contains="ИИ-разбор"
            ).exists()
        )

    def test_retryable_and_final_errors(self):
        self.analyze()
        worker.process_all(FakeKit(FakeModel(error=ProviderError("connection", True))))
        run = AssistantRun.objects.get()
        self.assertEqual((run.status, run.last_error), ("retry", "connection"))
        AssistantRun.objects.update(next_attempt_at=run.created_at)
        worker.process_all(FakeKit(FakeModel(error=ProviderError("refused", False))))
        run.refresh_from_db()
        self.assertEqual((run.status, run.last_error), ("failed", "refused"))

    def test_company_can_switch_off_before_run(self):
        self.analyze()
        AssistantSettings.objects.update(enabled=False)
        kit = FakeKit()
        worker.process_all(kit)
        run = AssistantRun.objects.get()
        self.assertEqual((run.status, run.last_error), ("failed", "unavailable"))
        self.assertEqual(kit.model.prompts, [])


@override_settings(CRM_AI=OLLAMA_WITH_SPEECH)
class CallAnalysisTests(AssistantFixtures):
    def setUp(self):
        super().setUp()
        self.enable()

    def test_call_is_transcribed_analyzed_and_audio_wiped(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.content)
        run = AssistantRun.objects.get()
        self.assertNotIn("fake-audio", run.audio)
        self.assertEqual(self.upload().status_code, 409)
        speech = FakeTranscriber()
        kit = FakeKit(transcriber=speech)
        worker.process_all(kit)
        run.refresh_from_db()
        self.assertEqual((run.status, run.audio), ("done", ""))
        self.assertEqual(speech.received, [(b"fake-audio", "call.mp3")])
        self.assertIn("Расшифровка звонка", kit.model.prompts[0])
        self.assertTrue(
            LeadActivity.objects.filter(
                lead=self.lead_record, kind="transcript", text__contains="сорвался"
            ).exists()
        )

    def test_upload_validation(self):
        self.assertEqual(self.upload(name="call.exe").status_code, 400)
        missing = self.client.post(
            f"/api/{self.url(f'leads/{self.lead_record.id}/assistant/call')}/", {}
        )
        self.assertEqual(missing.status_code, 400)

    @override_settings(CRM_AI=OLLAMA)
    def test_local_provider_without_speech_server(self):
        self.assertEqual(self.upload().status_code, 503)


class FactoryTests(SimpleTestCase):
    def test_kits_from_configuration(self):
        self.assertIsNone(kit_for(AssistantConfig()))
        with self.assertRaises(ImproperlyConfigured):
            kit_for(AssistantConfig(provider="skynet"))
        with self.assertRaises(ImproperlyConfigured):
            kit_for(AssistantConfig(provider="ollama"))
        anthropic_kit = kit_for(AssistantConfig(**ANTHROPIC))
        self.assertIsInstance(anthropic_kit, AnthropicKit)
        self.assertEqual(anthropic_kit.text_model().model, "claude-opus-5-5")
        self.assertIsNone(anthropic_kit.transcriber())
        ollama = kit_for(AssistantConfig(**OLLAMA))
        self.assertIsInstance(ollama, OllamaKit)
        self.assertFalse(ollama.external)
        self.assertIsNone(ollama.transcriber())
        self.assertEqual(
            str(ollama.text_model().client.base_url), "http://127.0.0.1:11434/v1/"
        )

    def test_redactor_masks_contacts_and_names(self):
        redact = Redactor({"Тестовая Мать": "Мать", "Пётр Тестов": "Пациент"})
        self.assertEqual(
            redact(
                "01.12 10:30 — Пётр Тестов: +7 (701) 000-00-99, a@b.kz. "
                "Звонила Тестовая Мать."
            ),
            "01.12 10:30 — Пациент: [телефон], [почта]. Звонила Мать.",
        )


class StubAnthropic:
    def __init__(self, stop_reason="end_turn", text='{"summary": "ok"}'):
        self.calls = []
        response = SimpleNamespace(
            stop_reason=stop_reason,
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=text),
            ],
        )
        self.beta = SimpleNamespace(
            messages=SimpleNamespace(
                create=lambda **kw: self.calls.append(kw) or response
            )
        )


class StubOpenAI:
    def __init__(self, finish_reason="stop", content='{"summary": "ok"}'):
        self.calls = []
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason=finish_reason,
                    message=SimpleNamespace(content=content),
                )
            ]
        )
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kw: self.calls.append(kw) or response
            )
        )


class AdapterTests(SimpleTestCase):
    schema = {"type": "object"}

    def test_anthropic_requests_schema_without_fallback(self):
        client = StubAnthropic()
        model = AnthropicTextModel(client, "claude-opus-5-5")
        self.assertEqual(
            model.complete_json("sys", "prompt", self.schema), {"summary": "ok"}
        )
        call = client.calls[0]
        self.assertEqual(call["model"], "claude-opus-5-5")
        self.assertNotIn("fallbacks", call)
        self.assertNotIn("betas", call)
        self.assertEqual(
            call["output_config"]["format"],
            {"type": "json_schema", "schema": self.schema},
        )

    def test_anthropic_refusal_and_bad_json(self):
        refused = AnthropicTextModel(StubAnthropic(stop_reason="refusal"), "m")
        with self.assertRaises(ProviderError) as error:
            refused.complete_json("s", "p", self.schema)
        self.assertEqual(
            (error.exception.code, error.exception.retryable), ("refused", False)
        )
        broken = AnthropicTextModel(StubAnthropic(text="не JSON"), "m")
        with self.assertRaises(ProviderError) as error:
            broken.complete_json("s", "p", self.schema)
        self.assertEqual(error.exception.code, "invalid_json")

    def test_openai_compatible_strict_schema(self):
        client = StubOpenAI()
        model = OpenAICompatibleTextModel(client, "test-model")
        self.assertEqual(
            model.complete_json("sys", "prompt", self.schema), {"summary": "ok"}
        )
        sent = client.calls[0]
        self.assertEqual(sent["messages"][0], {"role": "system", "content": "sys"})
        self.assertEqual(
            json.dumps(sent["response_format"]["json_schema"]["schema"]),
            json.dumps(self.schema),
        )
        with self.assertRaises(ProviderError):
            OpenAICompatibleTextModel(
                StubOpenAI(finish_reason="length"), "m"
            ).complete_json("s", "p", self.schema)
