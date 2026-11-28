from datetime import datetime, timezone
from threading import Lock
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ...contracts import AnalysisResult
from ...dialogs import DialogId, LEGACY_DIALOG
from ...local_api import ErrorResponse, LocalActionRoute, local_action
from ..documents import storage as documents
from .. import requirements as catalog
from . import llm_audit, matching, model_review, storage
from .models import AnalysisDocument, AnalysisRun, CoverageGap, CoverageSummary, ReviewUpdate, StartAnalysis
from .storage import count as count_analyses
from .storage import fetch as get_run
from .storage import initialize

router = APIRouter(
    prefix="/analyses", tags=["analysis"], route_class=LocalActionRoute,
    responses={code: {"model": ErrorResponse} for code in (403, 404, 409, 422, 429, 503)},
)
analysis_slot = Lock()


@router.get("")
def list_analyses(
    request: Request, dialog_id: DialogId = LEGACY_DIALOG, limit: Annotated[int | None, Query(ge=1, le=100)] = None,
) -> list[AnalysisRun]:
    return storage.list_runs(request.app.state.database_path, dialog_id, limit)


@router.get("/{analysis_id}")
def analysis_details(request: Request, analysis_id: UUID, dialog_id: DialogId = LEGACY_DIALOG) -> AnalysisRun:
    run = get_run(request.app.state.database_path, analysis_id, dialog_id)
    if run is None:
        raise HTTPException(404, "Проверка не найдена.")
    return run


@router.post("", status_code=201, dependencies=[Depends(local_action)])
def start_analysis(request: Request, data: StartAnalysis, dialog_id: DialogId = LEGACY_DIALOG) -> AnalysisRun:
    path = request.app.state.database_path
    if not analysis_slot.acquire(blocking=False):
        raise HTTPException(429, "Уже выполняется проверка. Повторите попытку после её завершения.")
    try:
        active = catalog.catalog().revision
        if data.revision is not None and active.revision != data.revision:
            raise HTTPException(409, "Активная редакция изменилась. Обновите страницу перед запуском.")
        requirements = catalog.applicable_revision_entries(catalog.catalog().entries)
        if not requirements:
            raise HTTPException(409, "В активной редакции нет требований.")

        selected = []
        sources = []
        for document_id in data.document_ids:
            document = documents.get_document(path, document_id, dialog_id)
            if document is None:
                raise HTTPException(404, "Один из выбранных документов не найден.")
            fragments = documents.read_fragments(path, document_id, dialog_id)
            selected.append(AnalysisDocument(**document.model_dump(), fragment_count=len(fragments)))
            sources.extend(matching.MatchSource(document, fragment) for fragment in fragments)

        run = AnalysisRun(
            id=uuid4(), document_ids=data.document_ids, state="running", results=[],
            revision=active.revision, source=active.source, revision_sha256=active.sha256,
            revision_date=active.revision_date, obtained_on=active.obtained_on,
            created_at=datetime.now(timezone.utc), documents=selected,
        )
        storage.insert(path, run, dialog_id)
        try:
            run.results = matching.evaluate(requirements, selected, sources)
            if data.use_llm:
                run.results = llm_audit.enrich_with_llm(run.results, max_checks=data.max_llm_checks)
            if data.use_model:
                model_review.review(run)
            run.state = "completed"
        except Exception:
            run.state = "failed"
            run.error = "Не удалось завершить предварительный анализ. Повторите проверку."
        storage.finish(path, run)
        return run
    finally:
        analysis_slot.release()


@router.put("/{analysis_id}/results/{requirement_id}/review", dependencies=[Depends(local_action)])
def review_result(
    request: Request, analysis_id: UUID, requirement_id: str, review: ReviewUpdate, dialog_id: DialogId = LEGACY_DIALOG,
) -> AnalysisResult:
    try:
        return storage.save_review(request.app.state.database_path, analysis_id, requirement_id, review, dialog_id)
    except storage.ReviewError as error:
        raise HTTPException(error.status, str(error)) from None


GAP_ORDER = {
    "не соответствует": 0,
    "частично соответствует": 1,
    "требуется проверка": 2,
}


@router.get("/{analysis_id}/coverage", response_model=CoverageSummary)
def analysis_coverage(request: Request, analysis_id: UUID, dialog_id: DialogId = LEGACY_DIALOG) -> CoverageSummary:
    run = get_run(request.app.state.database_path, analysis_id, dialog_id)
    if run is None:
        raise HTTPException(404, "Проверка не найдена.")
    counts = {
        "соответствует": 0,
        "частично соответствует": 0,
        "не соответствует": 0,
        "требуется проверка": 0,
        "недостаточно данных": 0,
    }
    gaps: list[CoverageGap] = []
    for item in run.results:
        effective = (item.review.corrected_status if item.review and item.review.corrected_status else None) or item.status
        counts[effective] = counts.get(effective, 0) + 1
        if effective in GAP_ORDER:
            gaps.append(CoverageGap(
                requirement_id=item.requirement_id,
                clause=item.source_reference.clause,
                status=effective,
                explanation=item.explanation,
                confidence=item.confidence,
                evidence_count=len(item.evidence),
            ))
    gaps.sort(key=lambda gap: (GAP_ORDER[gap.status], gap.requirement_id))
    total = len(run.results)
    assessed = total - counts["недостаточно данных"]
    rate = round((counts["соответствует"] + 0.5 * counts["частично соответствует"]) / total, 4) if total else 0.0
    return CoverageSummary(
        analysis_id=run.id,
        revision=run.revision,
        total=total,
        counts=counts,
        assessed_count=assessed,
        compliance_rate=rate,
        gaps=gaps,
    )
