"""Local retrieval for the supplied order and draft review aids."""
import re
from collections import Counter
from datetime import date
from functools import lru_cache
from math import fsum

from ... import config, ollama  # noqa: F401
from ...config import ROOT
from ...contracts import Requirement
from ..requirements import DEFERRED_FROM, DEFERRED_ID, applicable_revision_entries as active
from . import retrieval, vector_index
from .playbooks import PLAYBOOKS, REVIEW_STATUS

ORDER_URL = "https://publication.pravo.gov.ru/document/0001202506170011"
AMENDMENT_URL = "https://publication.pravo.gov.ru/document/0001202608110006"
DATA = ROOT / "data" / "knowledge_base"
EMBEDDING_MODEL = ollama.embedding_model()
REFERENCE = re.compile(r'\s*\(в ред\. Приказа ФСТЭК РФ\s+HYPERLINK\s+"https?://[^"]+"\s*от\s+08\.05\.2026\s+N\s+137\)')
HYPERLINK = re.compile(r'HYPERLINK\s+"https?://[^"]+"\s*')
VECTOR_PATH = DATA / "vectors.sqlite3"


@lru_cache(maxsize=256)
def _normalize_text(revision: str, text: str) -> str:
    if revision == "117-2026-05-08":
        text = REFERENCE.sub("", text)
    return HYPERLINK.sub("", text)


def normalized(row: Requirement) -> str:
    return _normalize_text(row.source_reference.revision, row.requirement_text)


DOCUMENT_TEMPLATES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(r"резервн\w*\s+копир|восстановлен|непрерывност", re.I),
        ("FSTEC117-MAIN-055", "FSTEC117-MAIN-052", "FSTEC117-MAIN-053", "FSTEC117-MAIN-054", "FSTEC117-MAIN-014"),
    ),
    (
        re.compile(r"классификац|акт[ауе]?\s+классификац", re.I),
        ("FSTEC117-APP-010", "FSTEC117-APP-001", "FSTEC117-APP-002", "FSTEC117-APP-003", "FSTEC117-APP-006", "FSTEC117-APP-007"),
    ),
    (
        re.compile(r"модел[иь]\s+угроз|оценк\w*\s+угроз|актуальн\w*\s+угроз", re.I),
        ("FSTEC117-MAIN-036", "FSTEC117-MAIN-029", "FSTEC117-MAIN-030", "FSTEC117-MAIN-011"),
    ),
    (
        re.compile(r"политик\w*\s+(?:защит\w*\s+информац|иб|информационн\w*\s+безопасност)|\bполитик[аиуе]\b", re.I),
        ("FSTEC117-MAIN-014", "FSTEC117-MAIN-015", "FSTEC117-MAIN-016", "FSTEC117-MAIN-017", "FSTEC117-MAIN-018", "FSTEC117-MAIN-019"),
    ),
    (
        re.compile(r"уязвимост", re.I),
        ("FSTEC117-MAIN-038", "FSTEC117-MAIN-039", "FSTEC117-MAIN-037", "FSTEC117-MAIN-066"),
    ),
    (
        re.compile(r"обновлен", re.I),
        ("FSTEC117-MAIN-039", "FSTEC117-MAIN-038", "FSTEC117-MAIN-037"),
    ),
    (
        re.compile(r"привилегирован|уч[её]тн\w*\s+запис", re.I),
        ("FSTEC117-MAIN-048", "FSTEC117-MAIN-014", "FSTEC117-MAIN-063"),
    ),
    (
        re.compile(r"удал[её]нн\w*\s+доступ|мобильн\w*\s+устройств|беспроводн", re.I),
        ("FSTEC117-MAIN-046", "FSTEC117-MAIN-042", "FSTEC117-MAIN-043", "FSTEC117-MAIN-044", "FSTEC117-MAIN-047"),
    ),
    (
        re.compile(r"мониторинг|событи[йя]\s+безопасност|инцидент", re.I),
        ("FSTEC117-MAIN-049", "FSTEC117-MAIN-063", "FSTEC117-MAIN-014"),
    ),
    (
        re.compile(r"уровн\w*\s+защищ[её]нност|\bкзи\b|\bузи\b|\bпзи\b", re.I),
        ("FSTEC117-MAIN-066", "FSTEC117-MAIN-067", "FSTEC117-MAIN-031", "FSTEC117-MAIN-033"),
    ),
    (
        re.compile(r"подрядн", re.I),
        ("FSTEC117-MAIN-058", "FSTEC117-MAIN-016", "FSTEC117-MAIN-024", "FSTEC117-MAIN-026"),
    ),
    (
        re.compile(r"физическ\w*\s+защит|с[ъь][её]мн\w*\s+носител", re.I),
        ("FSTEC117-MAIN-051", "FSTEC117-MAIN-014"),
    ),
    (
        re.compile(r"подразделен\w*\s+(?:по\s+защит|иб)|ответственн\w*\s+лиц|назначен\w*\s+ответствен", re.I),
        ("FSTEC117-MAIN-017", "FSTEC117-MAIN-018", "FSTEC117-MAIN-019", "FSTEC117-MAIN-020", "FSTEC117-MAIN-021"),
    ),
    (
        re.compile(r"искусственн\w*\s+интеллект|\bии\b", re.I),
        ("FSTEC117-MAIN-060", "FSTEC117-MAIN-061", "FSTEC117-MAIN-034"),
    ),
    (
        re.compile(r"безопасн\w*\s+разработк|разработк\w*\s+безопасн", re.I),
        ("FSTEC117-MAIN-050", "FSTEC117-MAIN-058", "FSTEC117-MAIN-014"),
    ),
    (
        re.compile(r"аттестац|сертифицированн\w*\s+сзи|\bсзи\b|средств\w*\s+защиты\s+информац", re.I),
        ("FSTEC117-MAIN-065", "FSTEC117-MAIN-071", "FSTEC117-MAIN-072", "FSTEC117-MAIN-062", "FSTEC117-MAIN-063"),
    ),
    (
        re.compile(r"внутренн\w*\s+(?:стандарт|регламент)", re.I),
        ("FSTEC117-MAIN-025", "FSTEC117-MAIN-026", "FSTEC117-MAIN-014"),
    ),
)


def template_requirements(entries: list[Requirement], query: str, *, limit: int = 6,
                          as_of: date | None = None) -> list[Requirement]:
    usable = active(entries, as_of)
    if retrieval.POINT.search(query.casefold()) or retrieval.IDENTIFIER.search(query):
        return []
    indexed = {row.requirement_id: row for row in usable}
    selected: list[Requirement] = []
    seen: set[str] = set()
    for pattern, ids in DOCUMENT_TEMPLATES:
        if not pattern.search(query):
            continue
        for req_id in ids:
            if req_id not in seen and req_id in indexed:
                seen.add(req_id)
                selected.append(indexed[req_id])
                if len(selected) >= limit:
                    return selected
    return selected


def rankings(entries: list[Requirement], query: str, point: str | None = None, *,
             digest: str = "", limit: int = 12, as_of: date | None = None,
             query_vector: list[float] | None = None, semantic: bool = True) -> retrieval.Ranking:
    usable = active(entries, as_of)
    identifiers = {match.upper() for match in retrieval.IDENTIFIER.findall(query)}
    clause_query = retrieval.POINT.search(query.casefold())
    point = point or (clause_query[1] if clause_query else None)
    appendix = "приложени" in query.casefold()
    exact = []
    if identifiers or point:
        for row in usable:
            clause = row.source_reference.clause.casefold()
            number = retrieval.POINT.search(clause)
            if row.requirement_id in identifiers or (not identifiers and number and number[1] == point
                                                     and ("приложени" in clause) == appendix):
                exact.append(row.requirement_id)
        return retrieval.Ranking(sorted(exact), [], [])
    sparse = retrieval.bm25(tuple((row.requirement_id, normalized(row)) for row in usable), query, limit)
    vectors = vector_index.load(VECTOR_PATH, digest, EMBEDDING_MODEL) if semantic and digest and query.strip() else {}
    dense = []
    if vectors:
        try:
            if query_vector is None:
                (query_vector,) = embeddings([query[:2200]], timeout=30)
            unit = vector_index.normalized_vector(query_vector)
            matches = [
                (-fsum(a * b for a, b in zip(unit, vector)), row.requirement_id)
                for row in usable
                if (vector := vectors.get(row.requirement_id)) is not None and len(vector) == len(unit)
            ]
            dense = [key for _, key in sorted(matches)[:limit]]
        except (ollama.ModelError, TimeoutError, ValueError):
            pass
    return retrieval.Ranking(exact, sparse, dense)


def retrieve(entries: list[Requirement], query: str, point: str | None, *, limit: int = 3,
             digest: str = "") -> list[Requirement]:
    indexed = {row.requirement_id: row for row in entries}
    found = rankings(entries, query, point, digest=digest, limit=max(limit, 12))
    return [indexed[key] for key in found.fused()[:limit]]


def embeddings(values: list[str], *, timeout: int = 180) -> list[list[float]]:
    result = ollama.request(
        "/api/embed",
        payload={
            "model": EMBEDDING_MODEL,
            "input": values,
            "keep_alive": "15m",
            "options": {"num_thread": ollama.num_threads()},
        },
        timeout=timeout,
    )
    vectors = result.get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(values):
        raise ollama.ModelError("Не удалось построить эмбеддинги.")
    return vectors


def review_sources(entries: list[Requirement], excerpts: str | list[str], digest: str, *,
                   semantic: bool = True) -> list[Requirement]:
    queries = list(dict.fromkeys(item.strip() for item in
                                ([excerpts] if isinstance(excerpts, str) else excerpts) if item.strip()))
    vectors = vector_index.load(VECTOR_PATH, digest, EMBEDDING_MODEL) if semantic else {}
    query_vectors = []
    if queries and vectors:
        try:
            query_vectors = embeddings([query[:2200] for query in queries], timeout=45)
        except (ollama.ModelError, TimeoutError):
            pass
    scores = Counter()
    for i, query in enumerate(queries):
        vector = query_vectors[i] if query_vectors else None
        found = rankings(entries, query, digest=digest, query_vector=vector, semantic=vector is not None)
        for rank, identifier in enumerate(found.fused(), 1):
            scores[identifier] += (3 if identifier in found.exact else 1) / (4 + rank)
    indexed = {row.requirement_id: row for row in entries}
    return [indexed[key] for key in sorted(scores, key=lambda key: (-scores[key], key))[:3]]


from .api import router  # noqa: E402, F401
