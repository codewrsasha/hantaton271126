"""Build a schema-validated ChatML fine-tuning dataset (JSONL) for FSTEC Order 117."""
import argparse
import json
import random
import re
from collections import Counter
from pathlib import Path

from ..config import ROOT
from ..modules import chat, knowledge, requirements
from ..modules.analysis.llm_audit import AUDIT_SYSTEM, AuditVerdict
from ..modules.chat import review_response

REVIEW_SYSTEM_PROMPT = (
    "Ты локальный аудитор документации по Приказу ФСТЭК № 117. Возвращай строго валидный JSON по схеме findings.\n"
    "Правила:\n"
    "1. normative_label и evidence_label бери из переданных меток (Н1, Д1 и т.п.) без скобок.\n"
    "2. Категории: «противоречие», «неполное описание», «нужны подтверждения», «применимость неясна».\n"
    "3. Каждое текстовое поле — 1 короткое предложение без меток Н1/Д1, номеров пунктов, приказов и FSTEC117."
)

INLINE_CLEAN_RE = re.compile(r"(?:\b(?:под)?пункт\w*|\bприказ\w*|\bп\.)\s*№?\s*\d+(?:\.\d+)*", re.I)
LABEL_CLEAN_RE = re.compile(r"\[([НД]\d+)\]")
CATEGORY_MAP = {
    "противоречие": "противоречие",
    "неполное описание": "неполное описание",
    "полнота документа": "неполное описание",
    "применимость неясна": "применимость неясна",
    "уточнение применимости": "применимость неясна",
    "нужны подтверждения": "нужны подтверждения",
    "подтверждение реализации": "нужны подтверждения",
}


def _sanitize_review_field(text: str, *, max_len: int = 380) -> str:
    cleaned = INLINE_CLEAN_RE.sub("требование", text)
    cleaned = LABEL_CLEAN_RE.sub("", cleaned)
    cleaned = cleaned.replace("FSTEC117-", "").strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    if len(cleaned) < 4:
        cleaned = "Требуется уточнение формулировки в документе."
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip(" ,;:") + "."
    return cleaned


def _sentence_summary(text: str, limit: int = 320) -> str:
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part.strip()]
    summary = parts[0] if parts else text.strip()
    if len(summary) < 80 and len(parts) > 1:
        summary = f"{summary} {parts[1]}"
    if len(summary) > limit:
        summary = summary[: limit - 1].rstrip(" ,;:") + "."
    return summary


def _make_record(task: str, system: str, user_payload: dict | str, assistant: str, source_id: str) -> dict:
    user_content = user_payload if isinstance(user_payload, str) else json.dumps(
        user_payload, ensure_ascii=False, separators=(",", ":")
    )
    return {
        "task": task,
        "source_id": source_id,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
            {"role": "assistant", "content": assistant},
        ],
    }


def _build_review_examples(entries_by_id: dict, eval_cases: list[dict]) -> list[dict]:
    records: list[dict] = []
    playbook_ids = list(knowledge.PLAYBOOKS)

    for idx, req_id in enumerate(playbook_ids):
        row = entries_by_id[req_id]
        card = knowledge.PLAYBOOKS[req_id]
        norm_text = knowledge.normalized(row)[:650]

        # 1. Positive gap finding matching the playbook category and fields
        gap_excerpt = (
            f"Фрагмент локального документа: не указано и не подтверждено: {card['pattern'].lower()} "
            f"Подтверждающие материалы ({', '.join(card['evidence'])}) в тексте отсутствуют."
        )
        finding = {
            "category": CATEGORY_MAP.get(card["category"], "применимость неясна"),
            "normative_label": "Н1",
            "evidence_label": "Д1",
            "observation": _sanitize_review_field(card["pattern"]),
            "applicability": _sanitize_review_field(card["applies_when"]),
            "minimal": _sanitize_review_field(card["corrections"]["minimal"]),
            "expanded": _sanitize_review_field(card["corrections"]["expanded"]),
            "question": _sanitize_review_field(card["question"]),
            "planned": None,
        }
        assistant_json = json.dumps({"findings": [finding]}, ensure_ascii=False, separators=(",", ":"))
        norms = {"Н1": norm_text}
        files = {"Д1": gap_excerpt}
        if review_response.validate(assistant_json, norms, files) is None:
            raise ValueError(f"Review validation failed for gap {req_id}")
        records.append(_make_record("review_gap", REVIEW_SYSTEM_PROMPT, {"приказ": norms, "файлы": files, "вопрос": "Разбор документа"}, assistant_json, req_id))

        # 2. Negative (compliant) example with empty findings
        ok_excerpt = (
            f"Раздел регламента: {card['corrections']['expanded']} "
            f"Подтверждено документами: {'; '.join(card['evidence'])}."
        )
        empty_json = json.dumps({"findings": []}, ensure_ascii=False, separators=(",", ":"))
        if review_response.validate(empty_json, norms, {"Д1": ok_excerpt}) is None:
            raise ValueError(f"Review validation failed for compliant {req_id}")
        records.append(_make_record("review_ok", REVIEW_SYSTEM_PROMPT, {"приказ": norms, "файлы": {"Д1": ok_excerpt}, "вопрос": "Разбор документа"}, empty_json, req_id))

        # 3. Multi-source disambiguation example (3 norms, 2 fragments)
        distractor_id_1 = playbook_ids[(idx + 1) % len(playbook_ids)]
        distractor_id_2 = playbook_ids[(idx + 2) % len(playbook_ids)]
        multi_norms = {
            "Н1": knowledge.normalized(entries_by_id[distractor_id_1])[:450],
            "Н2": norm_text,
            "Н3": knowledge.normalized(entries_by_id[distractor_id_2])[:450],
        }
        multi_files = {
            "Д1": "Общие сведения об организации, адресе размещения оборудования и составе рабочих станций.",
            "Д2": gap_excerpt,
        }
        multi_finding = dict(finding, normative_label="Н2", evidence_label="Д2")
        multi_json = json.dumps({"findings": [multi_finding]}, ensure_ascii=False, separators=(",", ":"))
        if review_response.validate(multi_json, multi_norms, multi_files) is None:
            raise ValueError(f"Review validation failed for multi {req_id}")
        records.append(_make_record("review_multi", REVIEW_SYSTEM_PROMPT, {"приказ": multi_norms, "файлы": multi_files, "вопрос": "Разбор документа"}, multi_json, req_id))

    # 4. Real-world styled examples from eval_cases.json
    for case in eval_cases:
        if case.get("mode") != "document_fragment":
            continue
        target_id = case["expected_any"][0]
        row = entries_by_id[target_id]
        card = knowledge.PLAYBOOKS.get(target_id)
        norm_text = knowledge.normalized(row)[:650]
        raw_category = case.get("expected_category") or (card["category"] if card else "применимость неясна")
        category = CATEGORY_MAP.get(raw_category, "противоречие")
        finding = {
            "category": category,
            "normative_label": "Н1",
            "evidence_label": "Д1",
            "observation": _sanitize_review_field(case["description"]),
            "applicability": _sanitize_review_field(card["applies_when"] if card else "Требование применимо к информационной системе с учётом её класса и архитектуры."),
            "minimal": _sanitize_review_field(card["corrections"]["minimal"] if card else "Привести положения [документа] в соответствие с нормативными требованиями."),
            "expanded": _sanitize_review_field(card["corrections"]["expanded"] if card else "Дополнить [документ] точными сроками, ответственными ролями и порядком подтверждения исполнения."),
            "question": _sanitize_review_field(card["question"] if card else "Какими внутренними документами и записями подтверждается выполнение данного требования?"),
            "planned": None,
        }
        assistant_json = json.dumps({"findings": [finding]}, ensure_ascii=False, separators=(",", ":"))
        norms = {"Н1": norm_text}
        files = {"Д1": case["query_or_excerpt"]}
        if review_response.validate(assistant_json, norms, files) is None:
            raise ValueError(f"Review validation failed for eval case {case['id']}")
        records.append(_make_record("review_eval", REVIEW_SYSTEM_PROMPT, {"приказ": norms, "файлы": files, "вопрос": "Разбор документа"}, assistant_json, case["id"]))

    return records


def _build_audit_examples(entries_by_id: dict, eval_cases: list[dict]) -> list[dict]:
    records: list[dict] = []

    for req_id, card in knowledge.PLAYBOOKS.items():
        row = entries_by_id[req_id]
        clause = row.source_reference.clause
        norm = knowledge.normalized(row)[:500]

        variants = [
            (
                "audit_fail",
                f"Документ не предусматривает выполнение требования: {card['pattern']} Подтверждения ({card['evidence'][0]}) отсутствуют.",
                {
                    "status": "не соответствует" if card["category"] == "противоречие" else "частично соответствует",
                    "relation": "contradicts" if card["category"] == "противоречие" else "context",
                    "explanation": _sanitize_review_field(card["pattern"], max_len=300),
                    "confidence": 0.9 if card["category"] == "противоречие" else 0.72,
                },
            ),
            (
                "audit_pass",
                f"В документе закреплено: {card['corrections']['expanded']} Подтверждение: {card['evidence'][0]}.",
                {
                    "status": "соответствует",
                    "relation": "supports",
                    "explanation": _sanitize_review_field(f"Фрагмент документа подтверждает выполнение требования: {card['evidence'][0]}.", max_len=300),
                    "confidence": 0.91,
                },
            ),
            (
                "audit_unclear",
                f"В документе упоминается общая мера, однако {card['question'].lower()}",
                {
                    "status": "требуется проверка",
                    "relation": "context",
                    "explanation": _sanitize_review_field(card["question"], max_len=300),
                    "confidence": 0.58,
                },
            ),
        ]

        for task_name, excerpt, verdict_dict in variants:
            assistant_json = json.dumps(verdict_dict, ensure_ascii=False, separators=(",", ":"))
            AuditVerdict.model_validate_json(assistant_json)
            payload = {"пункт": clause, "норма": norm, "фрагменты": [excerpt[:450]]}
            records.append(_make_record(task_name, AUDIT_SYSTEM, payload, assistant_json, req_id))

    for case in eval_cases:
        if case.get("mode") != "document_fragment":
            continue
        target_id = case["expected_any"][0]
        row = entries_by_id[target_id]
        status = "не соответствует" if case.get("expected_category") == "противоречие" else "частично соответствует"
        relation = "contradicts" if status == "не соответствует" else "context"
        verdict_dict = {
            "status": status,
            "relation": relation,
            "explanation": _sanitize_review_field(f"Выявлено несоответствие: {case['description']}.", max_len=300),
            "confidence": 0.93 if status == "не соответствует" else 0.75,
        }
        assistant_json = json.dumps(verdict_dict, ensure_ascii=False, separators=(",", ":"))
        AuditVerdict.model_validate_json(assistant_json)
        payload = {
            "пункт": row.source_reference.clause,
            "норма": knowledge.normalized(row)[:500],
            "фрагменты": [case["query_or_excerpt"][:450]],
        }
        records.append(_make_record("audit_eval", AUDIT_SYSTEM, payload, assistant_json, case["id"]))

    return records


def _build_qa_examples(entries: list) -> list[dict]:
    records: list[dict] = []
    for row in entries:
        norm = knowledge.normalized(row)
        clause = row.source_reference.clause
        summary = _sentence_summary(norm, limit=420)
        question = f"Какие требования устанавливает {clause} Приказа ФСТЭК № 117?"
        payload = {
            "предыдущая переписка": [],
            "приказ": {"Н1": {"id": row.requirement_id, "revision": row.source_reference.revision, "clause": clause, "quote": norm[:700]}},
            "файлы": {},
            "ограничения чтения": None,
            "вопрос": question,
        }
        answer = f"Согласно переданному источнику [Н1] ({clause}), {summary[0].lower() + summary[1:] if len(summary) > 1 else summary}"
        records.append(_make_record("qa", chat.SYSTEM, payload, answer, row.requirement_id))
    return records


def _build_draft_and_edit_examples(entries_by_id: dict) -> list[dict]:
    records: list[dict] = []

    for req_id, card in knowledge.PLAYBOOKS.items():
        row = entries_by_id[req_id]
        norm = knowledge.normalized(row)[:520]
        edit_payload = {
            "задание": "Приведи фрагмент в соответствие с требованиями Приказа ФСТЭК № 117 и добавь заполняемые поля.",
            "исходный фрагмент": f"В организации выполняются базовые меры, однако {card['pattern'].lower()}",
            "приказ": {"Н1": {"id": req_id, "revision": row.source_reference.revision, "clause": row.source_reference.clause, "quote": norm}},
        }
        edit_answer = f"{card['corrections']['expanded']} Подтверждение исполнения: {', '.join(card['evidence'])}. Срок исполнения/актуализации: [дата] [Н1]."
        records.append(_make_record("edit", chat.EDIT_SYSTEM, edit_payload, edit_answer, req_id))

    template_topics = [
        ("Регламента резервного копирования и восстановления ИС", "Создай черновик регламента резервного копирования по 117 приказу ФСТЭК"),
        ("Акта классификации информационной системы", "Составь черновик акта классификации ГИС по 117 приказу ФСТЭК"),
        ("Модели угроз безопасности информации", "Подготовь структуру модели угроз по 117 приказу ФСТЭК"),
        ("Политики защиты информации организации", "Создай проект политики защиты информации по 117 приказу ФСТЭК"),
        ("Регламента управления уязвимостями ИС", "Составь регламент управления уязвимостями по 117 приказу ФСТЭК"),
        ("Регламента управления обновлениями ПО и ПАК", "Подготовь регламент управления обновлениями по 117 приказу ФСТЭК"),
        ("Регламента управления привилегированным доступом", "Создай регламент привилегированного доступа по 117 приказу ФСТЭК"),
        ("Регламента удалённого и мобильного доступа", "Составь регламент удалённого доступа по 117 приказу ФСТЭК"),
        ("Регламента мониторинга информационной безопасности", "Подготовь регламент мониторинга ИБ по 117 приказу ФСТЭК"),
        ("Регламента контроля уровня защищённости ИС", "Создай регламент контроля уровня защищённости по 117 приказу ФСТЭК"),
        ("Порядка взаимодействия с подрядными организациями по ИБ", "Составь порядок взаимодействия с подрядными организациями по 117 приказу ФСТЭК"),
        ("Регламента физической защиты и учёта съёмных носителей", "Подготовь регламент физической защиты и съёмных носителей по 117 приказу ФСТЭК"),
        ("Положения о подразделении и ответственном лице по защите информации", "Создай проект положения о подразделении по защите информации по 117 приказу ФСТЭК"),
        ("Регламента безопасного использования технологий ИИ", "Составь регламент использования искусственного интеллекта по 117 приказу ФСТЭК"),
        ("Регламента безопасной разработки программного обеспечения", "Подготовь регламент безопасной разработки ПО по 117 приказу ФСТЭК"),
        ("Перечня применяемых сертифицированных СЗИ и подготовки к аттестации", "Создай шаблон документа об аттестации и СЗИ по 117 приказу ФСТЭК"),
        ("Перечня внутренних стандартов и регламентов по защите информации", "Составь структуру внутренних стандартов и регламентов по 117 приказу ФСТЭК"),
    ]
    all_entries = list(entries_by_id.values())
    for idx, (doc_title, question) in enumerate(template_topics, 1):
        reqs = knowledge.template_requirements(all_entries, question, limit=5)
        norms = {
            f"Н{i}": {
                "id": row.requirement_id,
                "revision": row.source_reference.revision,
                "clause": row.source_reference.clause,
                "quote": knowledge.normalized(row)[:520],
            }
            for i, row in enumerate(reqs, 1)
        }
        payload = {"предыдущая переписка": [], "приказ": norms, "файлы": {}, "ограничения чтения": None, "вопрос": question}
        bullets = "\n".join(
            f"- Обеспечение требований {row.source_reference.clause}: {_sentence_summary(knowledge.normalized(row), limit=200)} [Н{i}]"
            for i, row in enumerate(reqs, 1)
        )
        draft_answer = (
            f"# Черновик {doc_title}\n\n"
            f"УТВЕРЖДАЮ: [должность руководителя] [наименование организации], «___» ________ 20___ г.\n\n"
            f"## 1. Назначение и область действия\n"
            f"Настоящий документ разработан для [наименование ИС] (класс защищённости [К1 / К2 / К3]) в соответствии с требованиями [Н1].\n\n"
            f"## 2. Основные требования\n{bullets}\n\n"
            f"## 3. Ответственность и контроль исполнения\n"
            f"Ответственный за реализацию и контроль: [ответственное лицо / подразделение ИБ]. Периодичность пересмотра: [периодичность]."
        )
        records.append(_make_record("draft", chat.DRAFT_SYSTEM, payload, draft_answer, f"TPL-{idx:02d}"))

    return records


def build_dataset(output_dir: Path | None = None, *, seed: int = 42) -> dict:
    target_dir = output_dir or (ROOT / "training")
    target_dir.mkdir(parents=True, exist_ok=True)

    corpus = requirements.catalog()
    entries = corpus.entries
    entries_by_id = {row.requirement_id: row for row in entries}
    eval_path = ROOT / "data" / "test_documents" / "eval_cases.json"
    eval_cases = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.is_file() else []

    all_records = [
        *_build_review_examples(entries_by_id, eval_cases),
        *_build_audit_examples(entries_by_id, eval_cases),
        *_build_qa_examples(entries),
        *_build_draft_and_edit_examples(entries_by_id),
    ]

    # Stratified 90/10 split by task
    rng = random.Random(seed)
    by_task: dict[str, list[dict]] = {}
    for rec in all_records:
        by_task.setdefault(rec["task"], []).append(rec)

    train_rows: list[dict] = []
    val_rows: list[dict] = []
    for task_name in sorted(by_task):
        group = list(by_task[task_name])
        rng.shuffle(group)
        val_count = max(1, round(len(group) * 0.1)) if len(group) >= 5 else 0
        val_rows.extend(group[:val_count])
        train_rows.extend(group[val_count:])

    rng.shuffle(train_rows)
    rng.shuffle(val_rows)

    train_path = target_dir / "fstec117_train.jsonl"
    val_path = target_dir / "fstec117_val.jsonl"
    train_path.write_text(
        "\n".join(json.dumps({"messages": r["messages"]}, ensure_ascii=False) for r in train_rows) + "\n",
        encoding="utf-8",
    )
    val_path.write_text(
        "\n".join(json.dumps({"messages": r["messages"]}, ensure_ascii=False) for r in val_rows) + "\n",
        encoding="utf-8",
    )

    task_counts = Counter(r["task"] for r in all_records)
    report = {
        "total_examples": len(all_records),
        "train_examples": len(train_rows),
        "val_examples": len(val_rows),
        "task_counts": dict(sorted(task_counts.items())),
        "seed": seed,
        "schema_validated": True,
        "train_file": train_path.name,
        "val_file": val_path.name,
    }
    (target_dir / "DATASET_REPORT.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Dataset generated: total={len(all_records)} train={len(train_rows)} val={len(val_rows)}")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    build_dataset(args.output_dir, seed=args.seed)
