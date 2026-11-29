"""Read-only public knowledge endpoints; corpus updates use the local CLI."""
import json
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ... import ollama
from ...contracts import Requirement
from ...local_api import LocalActionRoute, local_action
from .. import knowledge, requirements
from . import vector_index

router = APIRouter(route_class=LocalActionRoute)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1500)
    limit: int = Field(default=5, ge=1, le=20)
    semantic: bool = True


def size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


@router.get("/knowledge-base/status", tags=["knowledge-base"])
def status() -> dict:
    corpus = requirements.catalog()
    vectors = vector_index.load(knowledge.VECTOR_PATH, corpus.revision.sha256, knowledge.EMBEDDING_MODEL)
    return {"revision": corpus.revision.revision, "source_hash": corpus.revision.sha256,
            "requirements": len(corpus.entries), "eligible_requirements": len(knowledge.active(corpus.entries)),
            "embedding_model": knowledge.EMBEDDING_MODEL, "vectors": len(vectors),
            "dimensions": len(next(iter(vectors.values()))) if vectors else None,
            "index_bytes": size(knowledge.VECTOR_PATH), "index_ready": bool(vectors)}


@router.get("/knowledge-base/documents", tags=["knowledge-base"])
def documents() -> list[dict]:
    try:
        registry = json.loads((knowledge.DATA / "DOCUMENT_REGISTRY.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        registry = []
    if not isinstance(registry, list):
        registry = []
    fields = ("id", "file", "url", "sha256", "status", "fragments")
    return [{key: row.get(key) for key in fields} for row in registry if isinstance(row, dict)]


@router.post("/knowledge-base/search", dependencies=[Depends(local_action)], tags=["knowledge-base"])
def search(body: SearchRequest) -> list[Requirement]:
    corpus = requirements.catalog()
    return knowledge.retrieve(corpus.entries, body.query, None, limit=body.limit,
                              digest=corpus.revision.sha256 if body.semantic else "")


@router.get("/models/status", tags=["system"])
def models() -> dict:
    try:
        response = ollama.request("/api/tags")
        models = response.get("models")
        if not isinstance(models, list):
            models = []
        installed = {
            row["name"]: row for row in models
            if isinstance(row, dict) and isinstance(row.get("name"), str)
        }
    except (ollama.ModelError, TimeoutError):
        installed = {}
    result = {}
    installed_names = set(installed)
    for role, name in (
        ("chat", ollama.model()),
        ("review", ollama.review_model()),
        ("document", ollama.doc_model()),
        ("embedding", knowledge.EMBEDDING_MODEL),
    ):
        item = installed.get(name) or (installed.get(f"{name}:latest") if ":" not in name else None) or {}
        result[role] = {
            "name": name,
            "available": ollama.has_installed_model(installed_names, name),
            "digest": item.get("digest"),
            "details": item.get("details"),
        }
    return result
