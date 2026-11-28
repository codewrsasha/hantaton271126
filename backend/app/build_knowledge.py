"""Build the offline index and inventory from approved local inputs."""
import argparse
import csv
import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import ollama
from .modules import knowledge as kb
from .modules.documents import pdf
from .modules.documents.models import RejectedUpload
from .modules.requirements import SOURCE, catalog

SOURCES = {
    "order-117-mirror.pdf": (
        kb.ORDER_URL,
        "https://af.1cfresh.com/files/Приказ%20ФСТЭК%20РФ%20от%2011.04.2025%20N%20117.pdf",
        "копия на зеркале, архив первоначальной редакции",
    ),
    "order-137.pdf": (
        kb.AMENDMENT_URL, "https://publication.pravo.gov.ru/file/pdf?eoNumber=0001202608110006",
        "официальная публикация изменений",
    ),
    "threat-method-2021.pdf": (
        "https://cbs.minzdrav.gov.ru/",
        "https://cbs.minzdrav.gov.ru/rails/active_storage/blobs/redirect/"
        "eyJfcmFpbHMiOnsibWVzc2FnZSI6IkJBaHBJUT09IiwiZXhwIjpudWxsLCJwdXIiOiJibG9iX2lkIn19"
        "--d0bf86ea88f3f112a7c14e327cd606bf28fa7f3a/met_doc_2021.02.05.pdf?disposition=attachment",
        "методика ФСТЭК от 05.02.2021, копия на сайте ФЦБС Минздрава",
    ),
}


def save_json(name: str, value) -> None:
    target = kb.DATA / name
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(stream.name, target)


def write_csv(name: str, rows: list[dict]) -> None:
    with (kb.DATA / name).open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def inventory() -> list[dict]:
    rows = [{
        "id": "order-117-json", "file": SOURCE.name, "url": kb.ORDER_URL, "download_url": "",
        "provenance": "предоставленный JSON; полная построчная сверка ожидается",
        "sha256": catalog().revision.sha256, "status": "indexed", "fragments": len(catalog().entries),
    }]
    for filename, (url, download_url, provenance) in SOURCES.items():
        path = kb.DATA / "originals" / filename
        row = dict(id=Path(filename).stem, file=filename, url=url, download_url=download_url, provenance=provenance,
                   sha256="", status="metadata_only", fragments=0)
        if path.is_file():
            raw = path.read_bytes()
            row["sha256"] = sha256(raw).hexdigest()
            try:
                extracted = pdf.extract(raw)
                row.update(status="archived" if extracted.fragments else "archived_no_text",
                           fragments=len(extracted.fragments))
                save_json(row["id"] + "-pages.json", [
                    {"location": fragment.location.model_dump(mode="json"), "text": fragment.text}
                    for fragment in extracted.fragments
                ])
            except RejectedUpload:
                row["status"] = "archived_extraction_rejected"
        rows.append(row)
    return rows


def build(*, refresh_vectors: bool = False) -> bool:
    kb.DATA.mkdir(parents=True, exist_ok=True)
    corpus = catalog()
    entries = corpus.entries
    registry = inventory()
    save_json("DOCUMENT_REGISTRY.json", registry)
    write_csv("DOCUMENT_REGISTRY.csv", registry)
    coverage = [
        {"requirement_id": row.requirement_id, "clause": row.source_reference.clause,
         "revision": row.source_reference.revision, "draft_review_card": kb.PLAYBOOKS.get(row.requirement_id, {}).get("id", "")}
        for row in entries
    ]
    write_csv("REQUIREMENTS_COVERAGE.csv", coverage)
    for filename, field in (
        ("NONCONFORMITY_CATALOG.json", "pattern"), ("CORRECTION_CATALOG.json", "corrections"),
        ("SPECIALIST_QUESTIONS.json", "question"), ("IMPLEMENTATION_EVIDENCE.json", "evidence"),
        ("ACTION_PLAN_CATALOG.json", "plan"),
    ):
        save_json(filename, [
            {"id": card["id"], "requirement_id": requirement_id, "status": "draft", field: card[field],
             "applies_when": card["applies_when"], **({"answers": kb.REVIEW_STATUS} if field == "question" else {})}
            for requirement_id, card in kb.PLAYBOOKS.items()
        ])
    save_json("MISSING_DOCUMENTS.json", [
        *[row for row in registry if row["status"] == "metadata_only"],
        {"id": "other-sources", "status": "pending", "scope": "смежные акты, стандарты, шаблоны и примеры"},
    ])
    save_json("VERIFICATION_REPORT.json", {
        "sha256": corpus.revision.sha256, "source_text_review": "pending",
        "effective_date_exception": {"id": kb.DEFERRED_ID, "from": kb.DEFERRED_FROM.isoformat(), "source": kb.AMENDMENT_URL},
        "verified": ["JSON schema", "unique requirement identifiers", "source file hashes"],
    })
    vectors = {}
    failure = None
    existing = kb.load_vectors()
    identifiers = {row.requirement_id for row in entries}
    if not refresh_vectors and existing.get("sha256") == corpus.revision.sha256 and existing.get("model") == kb.EMBEDDING_MODEL and set(existing.get("vectors", {})) == identifiers:
        vectors = existing["vectors"]
    else:
        try:
            for offset in range(0, len(entries), 3):
                group = entries[offset:offset + 3]
                batch = kb.embeddings([row.source_reference.clause + "\n" + kb.normalized(row) for row in group])
                vectors.update((row.requirement_id, value) for row, value in zip(group, batch, strict=True))
        except (ollama.ModelError, TimeoutError) as error:
            vectors = {}
            failure = str(error)
        if vectors:
            save_json("vectors.json", {"sha256": corpus.revision.sha256, "model": kb.EMBEDDING_MODEL, "vectors": vectors})
    if vectors:
        manifest = {"sha256": corpus.revision.sha256, "model": kb.EMBEDDING_MODEL, "vectors": vectors}
        kb.vector_index.install(kb.VECTOR_PATH, manifest, identifiers)
    save_json("INDEXING_REPORT.json", {
        "lexical_entries": len(entries), "vectors": len(vectors), "embedding_model": kb.EMBEDDING_MODEL, "error": failure,
    })
    cases = []
    for query, point, expected in (
        ("пункт 55", "55", "FSTEC117-MAIN-055"),
        ("приложение пункт 10", "10", "FSTEC117-APP-010"),
        ("FSTEC117-MAIN-036", None, "FSTEC117-MAIN-036"),
    ):
        found = [row.requirement_id for row in kb.retrieve(entries, query, point)]
        cases.append({"query": query, "expected_first": expected, "found": found, "passed": found[:1] == [expected]})
    save_json("EVALUATION_REPORT.json", {"retrieval": cases, "expert_review_scenarios": "pending"})
    print(f"requirements={len(entries)} draft_cards={len(kb.PLAYBOOKS)} vectors={len(vectors)} retrieval={sum(case['passed'] for case in cases)}/{len(cases)}")


    return bool(vectors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-vectors", action="store_true", help="Re-embed using the installed model")
    raise SystemExit(0 if build(refresh_vectors=parser.parse_args().refresh_vectors) else 1)
