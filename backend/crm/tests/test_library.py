import io
import json
from unittest.mock import patch
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from crm.assistant import knowledge, semantic
from crm.assistant.models import (
    AssistantRun,
    AssistantSettings,
    CreditEntry,
    UsageAttempt,
)
from crm.tests.test_assistant import OLLAMA, AssistantFixtures


@override_settings(CRM_AI=OLLAMA)
class Library(AssistantFixtures):
    def send(
        self,
        action="preview",
        name="Прайс.csv",
        raw=b"Plan;Price\nBasic;500000",
        **fields,
    ):
        if isinstance(raw, dict):
            raw = json.dumps(raw, ensure_ascii=False).encode()
        return self.client.post(
            "/api/" + self.url("assistant/library/" + action) + "/",
            {"file": SimpleUploadedFile(name, raw), **fields},
        )

    def test_import_publish_search_remove(self):
        branch = str(self.branch.pk)
        response = self.send(branch_id=branch)
        self.assertEqual(response.status_code, 200, response.content)
        items = response.json()["items"]
        self.assertEqual(items[0]["branch_id"], branch)
        self.assertIn("Price: 500000", items[0]["text"])
        self.assertEqual(items, self.send(branch_id=branch).json()["items"])
        self.assertFalse(AssistantSettings.objects.exists())
        self.assertFalse(CreditEntry.objects.exists())
        for i in range(40):
            items.append(dict(title=f"Условия {i}", text="д" * 1100, branch_id=""))
        data = dict(version=1, knowledge=items)
        self.assertEqual(self.send("save", raw=data).status_code, 200)
        self.assertEqual(self.send("save", raw=data).status_code, 409)
        for key, count in [(branch, 1), ("", 0)]:
            result = self.send(
                "search", raw=dict(data, branch_id=key, query="Basic")
            ).json()
            self.assertEqual(len(result["items"]), count)
        self.assertEqual(
            self.send("save", raw=dict(version=2, knowledge=[])).status_code, 200
        )
        self.assertEqual(AssistantSettings.objects.get().knowledge, [])
        self.assertFalse(AssistantRun.objects.exists())
        self.assertFalse(UsageAttempt.objects.exists())
        self.assertFalse(CreditEntry.objects.exclude(kind="trial").exists())

    def test_hidden_cells(self):
        from openpyxl import Workbook

        for hidden in ("row", "column"):
            book = Workbook()
            page = book.active
            page.append(["Услуга", "Цена"])
            page.append(["Курс", "100"])
            if hidden == "row":
                page.row_dimensions[2].hidden = True
            else:
                page.column_dimensions["B"].hidden = True
            data = io.BytesIO()
            book.save(data)
            self.assertEqual(
                self.send(name="test.xlsx", raw=data.getvalue()).status_code, 400
            )

    def test_published_vectors(self):
        from crm.assistant.models import KnowledgeVector

        if not semantic.installed():
            self.skipTest("Нет локальной E5")
        cfg = AssistantSettings.objects.create(
            organization=self.org,
            knowledge=[dict(title="Тариф", text="Стоимость", branch_id="")],
            features={"knowledge": True, "semantic": True},
        )
        semantic.publish(self.org.pk, cfg.version)
        self.assertEqual(
            KnowledgeVector.objects.filter(organization=self.org).count(), 1
        )
        with patch.object(semantic.Encoder, "passage", side_effect=AssertionError):
            self.assertTrue(semantic.similarities(self.org.pk, "цена", cfg.knowledge))
        cfg.version += 1
        cfg.knowledge = []
        cfg.save()
        semantic.publish(self.org.pk, cfg.version)
        self.assertFalse(KnowledgeVector.objects.exists())

    def test_formats(self):
        from openpyxl import Workbook

        book = Workbook()
        book.active.append(["Услуга", "Тенге"])
        book.active.append(["Программа", 400000])
        buf = io.BytesIO()
        book.save(buf)
        result = self.send(name="price.xlsx", raw=buf.getvalue())
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn("Тенге: 400000", result.json()["items"][0]["text"])
        book.active.append(["Ошибка", "=2+2"])
        buf = io.BytesIO()
        book.save(buf)
        self.assertEqual(self.send(name="a.xlsx", raw=buf.getvalue()).status_code, 400)
        buf = io.BytesIO()
        with ZipFile(buf, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Правила посещения</w:t></w:r></w:p></w:body></w:document>',
            )
        self.assertIn(
            "Правила посещения",
            self.send(name="rules.docx", raw=buf.getvalue()).json()["items"][0]["text"],
        )

    def test_pdf(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        buf = io.BytesIO()
        doc = PdfWriter()
        page = doc.add_blank_page(width=600, height=400)
        doc.write(buf)
        self.assertEqual(
            self.send(name="scan.pdf", raw=buf.getvalue()).status_code, 400
        )
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 50 300 Td (Price 450000 KZT) Tj ET")
        page[NameObject("/Contents")] = stream
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        buf = io.BytesIO()
        doc.write(buf)
        result = self.send(name="price.pdf", raw=buf.getvalue())
        self.assertEqual(result.status_code, 200, result.content)
        self.assertIn("450000", result.json()["items"][0]["text"])

    def test_limits(self):
        self.assertEqual(self.send(name="a.exe").status_code, 415)
        self.assertEqual(self.send(raw=b"x" * (5 * 1024**2 + 1)).status_code, 413)
        self.assertEqual(self.send(raw=b"a;b\n" + b"x" * 1300 + b";2").status_code, 400)
        self.assertEqual(self.send(name="bad.pdf").status_code, 400)
        self.assertEqual(self.send(branch_id=str(self.foreign.pk)).status_code, 400)
        from crm.core.throttle import throttle

        for _ in range(28):
            throttle("rag-import", self.org.pk, 30)
        self.assertEqual(self.send().status_code, 429)

    def test_permissions(self):
        self.client.force_login(self.manager)
        for action in ["preview", "search", "save"]:
            self.assertEqual(self.send(action).status_code, 403)

    def test_scope_before_embedding(self):
        rows = [
            dict(title=t, branch_id=b, text="прайс", origin="a" * 64)
            for t, b in [("общий", ""), ("второй", "other"), ("местный", "here")]
        ]
        with patch.object(semantic, "similarities", return_value=[0.9]) as score:
            found, used = knowledge.retrieve(self.org.pk, "here", rows, "вопрос", True)
            self.assertTrue(used)
            self.assertEqual(found, [rows[-1]])
            self.assertEqual(score.call_args.args[2], found)
            score.reset_mock()
            knowledge.retrieve(self.org.pk, "here", rows, "вопрос", False)
            score.assert_not_called()

    def test_local_model(self):
        if not semantic.installed():
            self.skipTest("Локальная E5 не установлена")
        rows = [
            dict(title="Тариф", text="Программа на месяц 400 000 тенге", branch_id=""),
            dict(
                title="Посещения",
                text="Родственники могут увидеть пациента по воскресеньям",
                branch_id="",
            ),
        ]
        for q, i in [
            ("Когда можно приехать к сыну?", 1),
            ("Бір айға қанша ақша керек?", 0),
        ]:
            result = self.send(
                "search", raw=dict(semantic=True, knowledge=rows, query=q)
            ).json()
            self.assertTrue(result["semantic"])
            self.assertEqual(result["items"][0], rows[i])
        self.assertFalse(CreditEntry.objects.exists())
        self.assertFalse(UsageAttempt.objects.exists())

    def test_generation_uses_selected_context_and_opt_out(self):
        from crm.assistant import worker
        from crm.tests.test_assistant import FakeKit, FakeModel
        from crm.tests.test_auto_assistant import incoming

        self.enable()
        self.cfg = AssistantSettings.objects.get(organization=self.org)
        self.cfg.knowledge = [
            dict(title="Посещения", text="Семья приходит по воскресеньям", branch_id="")
        ]
        self.cfg.features = dict(background=True, knowledge=True, semantic=True)
        self.cfg.feature_limits = {"background": 10}
        self.cfg.save()
        incoming(self.lead_record, "Когда приехать к сыну?")
        model = FakeModel()
        with patch.object(semantic, "similarities", return_value=[0.91]) as score:
            worker.process_all(FakeKit(model))
            score.assert_called_once()
            self.assertEqual(len(model.prompts), 1)
            self.assertIn("по воскресеньям", model.prompts[0])
            self.assertEqual(UsageAttempt.objects.count(), 1)
            score.reset_mock()
            self.cfg.features["semantic"] = False
            self.cfg.save()
            incoming(self.lead(), "Когда приехать к сыну?")
            worker.process_all(FakeKit(model))
            score.assert_not_called()
            self.assertNotIn("по воскресеньям", model.prompts[-1])

    def test_fallback_and_limits(self):
        rows = [dict(title=f"Цена {i}", text="тариф", branch_id="") for i in range(6)]
        with patch.object(semantic, "installed", return_value=False):
            found, mode = knowledge.retrieve(self.org.pk, "", rows, "Стоимость", True)
            self.assertFalse(mode)
            self.assertEqual(len(found), 3)
        with patch.object(semantic, "similarities", return_value=None):
            for _ in range(12):
                self.assertEqual(
                    self.send(
                        "search",
                        raw=dict(knowledge=rows, query="Стоимость", semantic=True),
                    ).status_code,
                    200,
                )
            self.assertEqual(
                self.send(
                    "search", raw=dict(knowledge=rows, query="Стоимость")
                ).status_code,
                429,
            )
