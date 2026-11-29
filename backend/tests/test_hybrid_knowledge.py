import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.modules import knowledge
from app.modules.chat import review_response
from app.modules.knowledge import vector_index
from app.modules.requirements import catalog


class KnowledgeTests(unittest.TestCase):
    def test_exact_scope_and_effective_date(self):
        entries = catalog().entries
        self.assertEqual(knowledge.rankings(entries, "пункт 10.").exact, ["FSTEC117-MAIN-010"])
        self.assertEqual(knowledge.rankings(entries, "п. 10 приложения").exact, ["FSTEC117-APP-010"])
        self.assertEqual(knowledge.rankings(entries, "пункт 32", as_of=date(2027, 3, 1)).fused(), [])
        self.assertEqual(knowledge.rankings(entries, "пункт 32", as_of=date(2027, 2, 28)).exact,
                         ["FSTEC117-MAIN-032"])

    def test_atomic_rebuild_and_filtering(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "vectors.sqlite3"
            digest = "corpus"
            model = knowledge.EMBEDDING_MODEL
            identifier = "FSTEC117-MAIN-055"
            manifest = {"sha256": digest, "model": model, "vectors": {identifier: [3, 4]}}
            vector_index.install(path, manifest, {identifier})
            vector_index.install(path, manifest, {identifier})
            self.assertEqual(list(vector_index.load(path, digest, model)), [identifier])
            self.assertEqual(vector_index.load(path, "different", model), {})
            with self.assertRaises(ValueError):
                vector_index.install(path, manifest, {"incomplete"})
            self.assertAlmostEqual(vector_index.load(path, digest, model)[identifier][0], 0.6)
            with patch.object(knowledge, "VECTOR_PATH", path):
                found = knowledge.rankings(catalog().entries, "восстановление", digest=digest,
                                           query_vector=[3, 4])
                self.assertEqual(found.dense, [identifier])

    def test_review_checks_source_bindings(self):
        fields = dict(category="нужны подтверждения", normative_label="Н1", evidence_label="Д1",
                      observation="Нужно уточнение", applicability="Если применима мера",
                      minimal="Описать порядок", expanded="Добавить подтверждение", question="Есть протокол?")
        norms, evidence = {"Н1": {}}, {"Д1": {}}
        raw = lambda data: json.dumps({"findings": [data]})
        accepted = review_response.validate(raw(fields), norms, evidence)
        self.assertIn("[Н1] [Д1]", review_response.render(accepted))
        self.assertIsNone(review_response.validate(raw(dict(fields, evidence_label="Д2")), norms, evidence))
        self.assertIsNone(review_response.validate(raw(dict(fields, observation="Согласно пункту 999.")), norms, evidence))
