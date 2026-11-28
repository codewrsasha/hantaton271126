from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator

from ...contracts import AnalysisResult, ComplianceStatus, ExpertReview
from ..documents.models import Document

RevisionKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")]


class StartAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_ids: list[UUID] = Field(min_length=1, max_length=16)
    revision: RevisionKey | None = None
    use_llm: bool = False
    max_llm_checks: int = Field(default=8, ge=1, le=25)
    use_model: bool = False

    @field_validator("document_ids")
    @classmethod
    def distinct_documents(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate documents")
        return value


class ReviewUpdate(ExpertReview):
    model_config = ConfigDict(extra="forbid")
    comment: str = Field(min_length=1, max_length=4000)


class AnalysisDocument(Document):
    fragment_count: int = Field(ge=0)


class AnalysisRun(BaseModel):
    id: UUID
    document_ids: list[UUID]
    state: Literal["queued", "running", "completed", "failed"]
    results: list[AnalysisResult]
    revision: str
    source: str
    revision_sha256: str
    revision_date: date
    obtained_on: date
    created_at: AwareDatetime
    documents: list[AnalysisDocument]
    error: str | None = None
    model_review: Literal["not_requested", "completed", "no_candidates", "unavailable"] = "not_requested"
    model_reviewed_count: int = Field(default=0, ge=0)
    model_review_error: str | None = None


class CoverageGap(BaseModel):
    requirement_id: str
    clause: str
    status: ComplianceStatus
    explanation: str
    confidence: float | None = None
    evidence_count: int = Field(ge=0)


class CoverageSummary(BaseModel):
    analysis_id: UUID
    revision: str
    total: int = Field(ge=0)
    counts: dict[str, int]
    assessed_count: int = Field(ge=0)
    compliance_rate: float = Field(ge=0.0, le=1.0)
    gaps: list[CoverageGap]
