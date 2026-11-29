"""Validate local review results against the context selected by the backend."""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=420)]
LABEL = re.compile(r"\[([НД]\d+)\]")
INLINE_REFERENCE = re.compile(r"(?:\b(?:под)?пункт\w*|\bприказ\w*|\bп\.)\s*№?\s*\d", re.I)


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["противоречие", "неполное описание", "применимость неясна", "нужны подтверждения"]
    normative_label: str = Field(pattern=r"^Н[1-9][0-9]*$")
    evidence_label: str = Field(pattern=r"^Д[1-9][0-9]*$")
    observation: Text
    applicability: Text
    minimal: Text
    expanded: Text
    question: Text
    planned: Text | None = None


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[Finding] = Field(max_length=4)


def validate(raw: str, norms: dict, excerpts: dict) -> Review | None:
    try:
        review = Review.model_validate_json(raw)
    except ValidationError:
        return None
    for item in review.findings:
        if item.normative_label not in norms or item.evidence_label not in excerpts:
            return None
        for field in (item.observation, item.applicability, item.minimal, item.expanded, item.question, item.planned):
            if field and (INLINE_REFERENCE.search(field) or LABEL.search(field) or "FSTEC117-" in field.upper()):
                return None
    return review


def render(review: Review) -> str:
    if not review.findings:
        return "По переданным фрагментам модель не сформировала замечаний с достаточным основанием."
    blocks = []
    for number, item in enumerate(review.findings, 1):
        identifier = f"З{number}"
        lines = [
            f"Наблюдение {identifier} · {item.category} [{item.normative_label}] [{item.evidence_label}]",
            item.observation, f"Применимость: {item.applicability}", "",
            f"Правки {identifier}", f"Минимальная: {item.minimal}", f"Расширенная: {item.expanded}",
        ]
        if item.planned:
            lines.append(f"Если мера ещё не реализована: {item.planned}")
        lines.extend(("", f"Вопрос {identifier} · {item.question}"))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
