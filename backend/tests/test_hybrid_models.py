import json
import unittest
from contextlib import AsyncExitStack
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from app import ollama
from app.main import create_app
from app.modules import chat, knowledge
from app.modules.chat import documents as chat_documents, review_response
from app.tools import build_finetune_dataset
from app.modules.analysis import llm_audit
from app.modules.documents import docx
from app.modules.documents.models import Document, Fragment
from app.contracts import AnalysisResult, DocxLocation, Evidence, RegulatorySource, Requirement, UnknownLocation
from app.modules.requirements import FixedRevision, Catalog, catalog

from tests.document_fixtures import docx as make_docx, paragraph
from tests.test_documents import BOUNDARY, form


class HybridModelsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async with AsyncExitStack() as stack:
            self.db_path = Path(stack.enter_context(TemporaryDirectory())) / "test.sqlite3"
            self.app = create_app(self.db_path)
            await stack.enter_async_context(self.app.router.lifespan_context(self.app))
            self.addAsyncCleanup(stack.pop_all().aclose)

    async def request(self, method, path, body=b"", *, content=b"application/json", dialog=None):
        headers = [
            (b"host", b"localhost:8000"),
            (b"content-type", content),
            (b"x-inspector-action", b"1"),
        ]
        if dialog is not None:
            headers.append((b"x-dialog-id", str(dialog).encode()))
        messages = []

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            messages.append(message)

        await self.app({
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": b"",
            "root_path": "", "headers": headers,
            "server": ("localhost", 8000), "client": ("127.0.0.1", 12345),
        }, receive, send)
        return messages[0]["status"], dict(messages[0]["headers"]), b"".join(m["body"] for m in messages[1:])

    def test_normalized_strips_hyperlink_artifacts(self):
        entries = catalog().entries
        self.assertTrue(any("HYPERLINK" in row.requirement_text for row in entries))
        for row in entries:
            clean = knowledge.normalized(row)
            self.assertNotIn("HYPERLINK", clean)
            self.assertNotIn("https://", clean)

    async def test_draft_mode_routes_to_doc_model_and_citations(self):
        dialog = uuid4()
        payload = {"question": "Создай черновик регламента резервного копирования по 117 приказу ФСТЭК"}
        with patch("app.ollama.answer", return_value="# Регламент\n\nТекст [Н1].") as mock_answer:
            status, _, raw = await self.request("POST", "/api/v1/chat/messages", json.dumps(payload).encode(), dialog=dialog)
        self.assertEqual(status, 200)
        reply = json.loads(raw)
        self.assertTrue(reply["generated"])
        self.assertGreaterEqual(len(reply["citations"]), 1)
        self.assertEqual(mock_answer.call_args.kwargs.get("model_name"), ollama.doc_model())
        messages = mock_answer.call_args.args[0]
        self.assertIn("разработке документов", messages[0]["content"])
        user_payload = json.loads(messages[1]["content"])
        self.assertTrue(user_payload["приказ"])

    async def test_edit_mode_passes_order_117_citations_and_uses_doc_model(self):
        dialog = uuid4()
        status, _, raw_doc = await self.request(
            "POST", "/api/v1/documents",
            form(make_docx(paragraph("Резервное копирование выполняется без проверки восстановления.")), "policy.docx"),
            content=b"multipart/form-data; boundary=" + BOUNDARY,
            dialog=dialog,
        )
        self.assertEqual(status, 201)
        doc_id = json.loads(raw_doc)["id"]
        payload = {
            "question": "Приведи фрагмент в соответствие с требованиями резервного копирования и восстановления",
            "document_id": doc_id,
            "edit_text": "Резервное копирование выполняется еженедельно без проверки восстановления.",
        }
        with patch("app.ollama.answer", return_value="Обновлённый текст регламента.") as mock_answer:
            status, _, raw = await self.request("POST", "/api/v1/chat/messages", json.dumps(payload).encode(), dialog=dialog)
        self.assertEqual(status, 200)
        reply = json.loads(raw)
        self.assertEqual(reply["answer"], "Обновлённый текст регламента.")
        self.assertGreaterEqual(len(reply["citations"]), 1)
        self.assertEqual(mock_answer.call_args.kwargs.get("model_name"), ollama.doc_model())
        user_payload = json.loads(mock_answer.call_args.args[0][1]["content"])
        self.assertTrue(user_payload["приказ"])

    async def test_export_docx_roundtrip_passes_internal_extractor(self):
        body = {
            "title": "Политика защиты информации",
            "content": "## 1. Общие положения\nНастоящая политика разработана по приказу ФСТЭК № 117.\n\n## 2. Меры защиты\nТребуется контроль конфигураций.",
            "filename": "policy_117.docx",
        }
        status, headers, content = await self.request(
            "POST", "/api/v1/documents/export-docx", json.dumps(body).encode(),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"wordprocessingml.document", headers[b"content-type"])
        extracted = docx.extract(content)
        self.assertEqual(extracted.format, "docx")
        joined = "\n".join(fragment.text for fragment in extracted.fragments)
        self.assertIn("Политика защиты информации", joined)
        self.assertIn("приказу ФСТЭК № 117", joined)

    def test_document_templates_cover_valid_ids_and_key_documents(self):
        entries = catalog().entries
        valid_ids = {row.requirement_id for row in entries}
        for _, req_ids in knowledge.DOCUMENT_TEMPLATES:
            for req_id in req_ids:
                self.assertIn(req_id, valid_ids)

        backup_ids = [r.requirement_id for r in knowledge.template_requirements(
            entries, "Создай черновик регламента резервного копирования по 117 приказу ФСТЭК", limit=6
        )]
        self.assertEqual(backup_ids[:4], ["FSTEC117-MAIN-055", "FSTEC117-MAIN-052", "FSTEC117-MAIN-053", "FSTEC117-MAIN-054"])

        act_ids = [r.requirement_id for r in knowledge.template_requirements(
            entries, "Составь акт классификации ИС", limit=6
        )]
        for expected in ("FSTEC117-APP-010", "FSTEC117-APP-001", "FSTEC117-APP-006", "FSTEC117-APP-007"):
            self.assertIn(expected, act_ids)

        policy_ids = [r.requirement_id for r in knowledge.template_requirements(
            entries, "Подготовь политику защиты информации", limit=6
        )]
        for expected in ("FSTEC117-MAIN-014", "FSTEC117-MAIN-015", "FSTEC117-MAIN-016"):
            self.assertIn(expected, policy_ids)

        self.assertEqual(knowledge.template_requirements(entries, "Создай документ по пункту 55", limit=6), [])

    def test_playbooks_cover_valid_ids_and_required_fields(self):
        valid_ids = {row.requirement_id for row in catalog().entries}
        self.assertGreaterEqual(len(knowledge.PLAYBOOKS), 25)
        for req_id, card in knowledge.PLAYBOOKS.items():
            self.assertIn(req_id, valid_ids)
            for key in ("id", "category", "applies_when", "pattern", "corrections", "evidence", "question", "plan"):
                self.assertIn(key, card)
            self.assertEqual(set(card["corrections"]), {"minimal", "expanded", "planned"})

    def test_smart_review_sampling_skips_headings_and_picks_gap_sections(self):
        doc = Document(id=uuid4(), filename="passport.docx", format="docx", size_bytes=100, state="extracted")
        fragments = [
            Fragment("1. Общие сведения", DocxLocation(kind="docx_section", section="1. Общие сведения")),
            Fragment("Организация: МБДОУ Солнышко. Обычное описание местоположения кабинета без нарушений.", DocxLocation(kind="docx_section", section="1. Общие сведения")),
            Fragment("2. Доступ", DocxLocation(kind="docx_section", section="2. Доступ")),
            Fragment("Совмещены роли администрирования и безопасности; отсутствует MFA и удаленный доступ не описан.", DocxLocation(kind="docx_section", section="2. Доступ")),
            Fragment("3. Средства защиты", DocxLocation(kind="docx_section", section="3. Средства защиты")),
            Fragment("Сертификат ФСТЭК России истек, сведения о классе защиты СЗИ отсутствуют.", DocxLocation(kind="docx_section", section="3. Средства защиты")),
            Fragment("4. Аттестация", DocxLocation(kind="docx_section", section="4. Аттестация")),
            Fragment("Аттестат соответствия: № ___, выдан ___ (аттестация ГИС не подтверждена).", DocxLocation(kind="docx_section", section="4. Аттестация")),
            Fragment("5. Контроль", DocxLocation(kind="docx_section", section="5. Контроль")),
            Fragment("Сведения о контроле уровня защищенности полностью отсутствуют, отчет не оформлялся.", DocxLocation(kind="docx_section", section="5. Контроль")),
        ]
        evidence, complete = chat_documents.sample(doc, fragments, 4, exact_excerpts=True)
        self.assertFalse(complete)
        self.assertEqual(len(evidence), 4)
        sections = [item.location.section for item in evidence]
        self.assertEqual(sections, ["2. Доступ", "3. Средства защиты", "4. Аттестация", "5. Контроль"])

    async def test_analysis_use_llm_and_coverage_map(self):
        dialog = uuid4()
        status, _, raw_doc = await self.request(
            "POST", "/api/v1/documents",
            form(make_docx(paragraph("Обновления", heading=True) + paragraph("Уязвимости устраняются за 30 дней, обновления ставятся автоматически.")), "reg.docx"),
            content=b"multipart/form-data; boundary=" + BOUNDARY,
            dialog=dialog,
        )
        self.assertEqual(status, 201)
        doc_id = json.loads(raw_doc)["id"]

        meta = FixedRevision(
            order_number="117", revision="test-rev", revision_date="2026-05-08",
            obtained_on="2026-11-28", source="test", sha256="b" * 64, requirement_count=3,
        )
        entries = [
            Requirement(requirement_id="FSTEC117-MAIN-038", requirement_text="уязвимости 30 дней",
                        source_reference=RegulatorySource(order_number="117", revision="test-rev", clause="Пункт 38")),
            Requirement(requirement_id="FSTEC117-MAIN-039", requirement_text="обновления автоматически",
                        source_reference=RegulatorySource(order_number="117", revision="test-rev", clause="Пункт 39")),
            Requirement(requirement_id="FSTEC117-MAIN-055", requirement_text="резервное копирование",
                        source_reference=RegulatorySource(order_number="117", revision="test-rev", clause="Пункт 55")),
        ]
        verdicts = iter([
            json.dumps({"status": "не соответствует", "relation": "contradicts",
                        "explanation": "Срок 30 дней нарушает требование.", "confidence": 0.92}),
            json.dumps({"status": "соответствует", "relation": "supports",
                        "explanation": "Порядок обновлений подтверждён фрагментом.", "confidence": 0.88}),
        ])
        with patch("app.modules.analysis.catalog.catalog", return_value=Catalog(revision=meta, entries=entries)), \
             patch("app.ollama.answer", side_effect=lambda *a, **kw: next(verdicts)):
            st, _, raw_run = await self.request(
                "POST", "/api/v1/analyses",
                json.dumps({"document_ids": [doc_id], "use_llm": True, "max_llm_checks": 2}).encode(),
                dialog=dialog,
            )
        self.assertEqual(st, 201)
        run = json.loads(raw_run)
        by_id = {r["requirement_id"]: r for r in run["results"]}
        self.assertEqual(by_id["FSTEC117-MAIN-038"]["status"], "не соответствует")
        self.assertEqual(by_id["FSTEC117-MAIN-038"]["evidence"][0]["relation"], "contradicts")
        self.assertEqual(by_id["FSTEC117-MAIN-039"]["status"], "соответствует")
        self.assertEqual(by_id["FSTEC117-MAIN-039"]["evidence"][0]["relation"], "supports")
        self.assertEqual(by_id["FSTEC117-MAIN-055"]["status"], "недостаточно данных")

        st_cov, _, raw_cov = await self.request("GET", f"/api/v1/analyses/{run['id']}/coverage", dialog=dialog)
        self.assertEqual(st_cov, 200)
        cov = json.loads(raw_cov)
        self.assertEqual(cov["total"], 3)
        self.assertEqual(cov["assessed_count"], 2)
        self.assertEqual(cov["counts"]["не соответствует"], 1)
        self.assertEqual(cov["counts"]["соответствует"], 1)
        self.assertEqual(len(cov["gaps"]), 1)
        self.assertEqual(cov["gaps"][0]["requirement_id"], "FSTEC117-MAIN-038")

    def test_analysis_llm_compliance_falls_back_on_unknown_location(self):
        item = AnalysisResult(
            requirement_id="FSTEC117-MAIN-038",
            requirement_text="Текст нормы.",
            source_reference=RegulatorySource(order_number="117", revision="test", clause="Пункт 38"),
            status="требуется проверка",
            evidence=[Evidence(
                document_id=uuid4(), filename="plain.docx", excerpt="Фрагмент текста без раздела.",
                location=UnknownLocation(kind="unknown"), relation="context",
            )],
            explanation="Найдены совпадения.",
        )
        verdict = json.dumps({
            "status": "соответствует", "relation": "supports",
            "explanation": "Фрагмент подтверждает выполнение нормы.", "confidence": 0.8,
        })
        with patch("app.ollama.answer", return_value=verdict):
            enriched = llm_audit.enrich_with_llm([item], max_checks=1)
        self.assertEqual(enriched[0].status, "требуется проверка")
        self.assertEqual(enriched[0].evidence[0].relation, "context")

    async def test_chat_stream_emits_meta_tokens_and_done(self):
        dialog = uuid4()
        payload = {"question": "Какой срок устранения критических уязвимостей по 117 приказу?"}
        with patch("app.ollama.stream_answer", return_value=iter(["Не более ", "24 часов."])):
            status, headers, raw = await self.request(
                "POST", "/api/v1/chat/stream", json.dumps(payload).encode(), dialog=dialog,
            )
        self.assertEqual(status, 200)
        self.assertIn(b"text/event-stream", headers[b"content-type"])
        body = raw.decode("utf-8")
        self.assertIn("event: meta", body)
        self.assertIn("event: token", body)
        self.assertIn('"delta": "Не более "', body)
        self.assertIn("event: done", body)
        self.assertIn('"answer": "Не более 24 часов."', body)
        self.assertFalse(chat.generation_slot.locked())

    def test_build_finetune_dataset_validates_all_schemas(self):
        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            report = build_finetune_dataset.build_dataset(out_dir, seed=42)
            self.assertGreaterEqual(report["total_examples"], 250)
            self.assertTrue(report["schema_validated"])

            train_lines = (out_dir / "fstec117_train.jsonl").read_text(encoding="utf-8").splitlines()
            val_lines = (out_dir / "fstec117_val.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(train_lines) + len(val_lines), report["total_examples"])
            self.assertFalse(set(train_lines) & set(val_lines))

            for raw_line in train_lines + val_lines:
                record = json.loads(raw_line)
                msgs = record["messages"]
                self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant"])
                if "схеме findings" in msgs[0]["content"]:
                    user_obj = json.loads(msgs[1]["content"])
                    validated = review_response.validate(msgs[2]["content"], user_obj["приказ"], user_obj["файлы"])
                    self.assertIsNotNone(validated)
                elif "поле confidence" in msgs[0]["content"].casefold():
                    llm_audit.AuditVerdict.model_validate_json(msgs[2]["content"])

    async def test_scanned_pdf_russian_ocr_extracts_text(self):
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (760, 200), "white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 28)
        draw.text((24, 30), "ТЕХНИЧЕСКИЙ ПАСПОРТ ГИС", fill="black", font=font)
        draw.text((24, 90), "Приказ ФСТЭК России 117", fill="black", font=font)
        pdf_buf = BytesIO()
        img.save(pdf_buf, format="PDF", resolution=150.0)

        dialog = uuid4()
        status, _, raw_doc = await self.request(
            "POST", "/api/v1/documents",
            form(pdf_buf.getvalue(), "scan_passport.pdf"),
            content=b"multipart/form-data; boundary=" + BOUNDARY,
            dialog=dialog,
        )
        self.assertEqual(status, 201)
        doc = json.loads(raw_doc)
        self.assertEqual(doc["format"], "pdf")
        self.assertEqual(doc["state"], "extracted")
        self.assertIsNone(doc["issue"])

        st_frag, _, raw_frags = await self.request("GET", f"/api/v1/documents/{doc['id']}/fragments", dialog=dialog)
        self.assertEqual(st_frag, 200)
        frags = json.loads(raw_frags)
        self.assertEqual(len(frags), 1)
        self.assertEqual(frags[0]["location"], {"kind": "pdf_page", "page": 1})
        self.assertIn("ПАСПОРТ", frags[0]["text"].upper())
        self.assertIn("117", frags[0]["text"])
