"""LLM-assisted compliance evaluation for matched FSTEC Order 117 requirements."""
import json
import logging
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ... import ollama
from ...contracts import AnalysisResult, EvidenceRelation
from .. import knowledge

logger = logging.getLogger("uvicorn.error")

AUDIT_SYSTEM = (
    "Ты локальный аудитор соответствия требованиям Приказа ФСТЭК России № 117. "
    "Оцени, подтверждают ли переданные фрагменты документа выполнение указанной нормы или противоречат ей. "
    "Отвечай строго валидным JSON по схеме. "
    "Статус «соответствует» ставь только при прямом подтверждении выполнения; "
    "«не соответствует» — при прямом нарушении, противоречии или запрещённом действии; "
    "«частично соответствует» — если требование выполнено не полностью; "
    "«требуется проверка» — если фрагмент относится к теме, но подтверждений недостаточно. "
    "В поле confidence укажи число от 0.0 до 1.0. "
    "В поле explanation напиши 1 короткое предложение на русском языке без вымышленных фактов."
)


class AuditVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["соответствует", "частично соответствует", "не соответствует", "требуется проверка"]
    relation: Literal["supports", "contradicts", "context"]
    explanation: str = Field(min_length=10, max_length=350)
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("confidence", mode="before")
    @classmethod
    def normalize_confidence(cls, value):
        if isinstance(value, (int, float)) and value > 1.0:
            value = value / 100.0
        return max(0.0, min(1.0, float(value))) if isinstance(value, (int, float)) else value


def _apply_verdict(item: AnalysisResult, verdict: AuditVerdict) -> AnalysisResult:
    status = verdict.status
    evidence = [ev.model_copy() for ev in item.evidence]
    if not evidence:
        return item

    if status == "соответствует":
        traceable = next((i for i, ev in enumerate(evidence) if ev.location.kind != "unknown"), None)
        if traceable is not None:
            evidence[traceable] = evidence[traceable].model_copy(update={"relation": "supports"})
        else:
            status = "требуется проверка"
    elif status == "не соответствует":
        evidence[0] = evidence[0].model_copy(update={"relation": "contradicts"})
    elif status == "частично соответствует":
        if verdict.relation == "contradicts":
            evidence[0] = evidence[0].model_copy(update={"relation": "contradicts"})
        elif verdict.relation == "supports":
            traceable = next((i for i, ev in enumerate(evidence) if ev.location.kind != "unknown"), None)
            if traceable is not None:
                evidence[traceable] = evidence[traceable].model_copy(update={"relation": "supports"})

    return AnalysisResult(
        requirement_id=item.requirement_id,
        requirement_text=item.requirement_text,
        source_reference=item.source_reference,
        status=status,
        evidence=evidence,
        explanation=verdict.explanation.strip(),
        confidence=round(verdict.confidence, 3),
        review=item.review,
    )


def enrich_with_llm(results: list[AnalysisResult], *, max_checks: int = 8) -> list[AnalysisResult]:
    candidates = [
        (idx, item)
        for idx, item in enumerate(results)
        if item.evidence
    ]
    if not candidates:
        return results

    candidates.sort(key=lambda pair: (
        0 if pair[1].requirement_id in knowledge.PLAYBOOKS else 1,
        -len(pair[1].evidence),
        pair[0],
    ))
    selected = candidates[:max_checks]
    schema = AuditVerdict.model_json_schema()
    updated = list(results)

    for idx, item in selected:
        payload = {
            "пункт": item.source_reference.clause,
            "норма": knowledge.normalized(item)[:500],
            "фрагменты": [ev.excerpt[:450] for ev in item.evidence[:2]],
        }
        messages = [
            {"role": "system", "content": AUDIT_SYSTEM},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
        ]
        try:
            raw = ollama.answer(
                messages,
                max_tokens=240,
                timeout=75,
                schema=schema,
                model_name=ollama.review_model(),
            )
            verdict = AuditVerdict.model_validate_json(raw)
            updated[idx] = _apply_verdict(item, verdict)
        except (ollama.ModelError, TimeoutError, ValidationError) as error:
            logger.warning("LLM audit skipped for %s: %s", item.requirement_id, error)
            continue
    return updated
