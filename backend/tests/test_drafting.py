import unittest

from app.modules.drafting import TYPES, UNKNOWN, assemble_draft


class DraftingTests(unittest.TestCase):
    template = TYPES["threat_model"]
    answers = [
        "Учебный центр «Маяк»",
        "Портал заявок",
        "В систему входят веб-интерфейс и база данных.",
        "С системой работают сотрудники и служба поддержки.",
        "Сбой хранилища может привести к потере заявок.",
    ]

    def test_repeated_titles_are_replaced_with_matching_answers(self):
        generated = {
            f"section_{i}": f"**{heading.replace('ё', 'е')}**."
            for i, heading in enumerate(self.template.sections, 1)
        }
        draft = assemble_draft(self.template, self.answers, generated)
        texts = [block.runs[0].text for block in draft.blocks]
        self.assertTrue(draft.used_source_answers)
        for heading, answer in zip(self.template.sections, self.answers[2:], strict=True):
            self.assertEqual(texts.count(heading), 1)
            self.assertEqual(texts[texts.index(heading) + 1], answer)

    def test_generated_text_preserves_source_details_and_skipped_answers(self):
        answers = [*self.answers[:4], UNKNOWN]
        heading = self.template.sections[0]
        rewritten = "Портал заявок состоит из веб-интерфейса и базы данных."
        draft = assemble_draft(self.template, answers, {
            "section_1": f"{heading}\n{rewritten}",
            "section_2": self.answers[3],
            "section_3": "Сведения, отсутствующие в ответах.",
        })
        texts = [block.runs[0].text for block in draft.blocks]
        self.assertFalse(draft.used_source_answers)
        self.assertEqual(texts[texts.index(heading) + 1], rewritten)
        self.assertEqual(texts[texts.index(self.template.sections[2]) + 1], UNKNOWN)
        self.assertIn(f"{heading}: {self.answers[2]}", texts)
        self.assertEqual(texts.count(self.answers[3]), 1)
        self.assertNotIn("Сведения, отсутствующие в ответах.", texts)

    def test_empty_or_unusable_model_output_preserves_all_answers(self):
        draft = assemble_draft(self.template, self.answers, {})
        self.assertTrue(draft.used_source_answers)
        combined = "\n".join(block.runs[0].text for block in draft.blocks)
        for answer in self.answers:
            self.assertIn(answer, combined)
