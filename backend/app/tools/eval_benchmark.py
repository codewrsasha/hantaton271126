"""Evaluate DOCX extraction, RAG retrieval, and optional live review on test documents."""
import argparse
import json
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from ..config import ROOT
from ..modules import chat, knowledge, requirements
from ..modules.documents import docx


def check_documents(docs_dir: Path) -> list[dict]:
    summary = []
    for path in sorted(docs_dir.glob("*.docx")):
        extracted = docx.extract(path.read_bytes())
        sections = sorted({
            frag.location.section
            for frag in extracted.fragments
            if frag.location.kind == "docx_section"
        })
        summary.append({
            "filename": path.name,
            "bytes": path.stat().st_size,
            "state": extracted.state,
            "fragments": len(extracted.fragments),
            "sections": sections,
            "issue": extracted.issue.model_dump() if extracted.issue else None,
        })
    return summary


def evaluate_retrieval(cases: list[dict]) -> dict:
    corpus = requirements.catalog()
    digest = corpus.revision.sha256
    results = []
    hits_top1 = 0
    hits_top3 = 0
    hits_all = 0

    for case in cases:
        expected = set(case["expected_any"])
        if case["mode"] == "draft_query":
            citations = chat.catalog_sources(case["query_or_excerpt"], limit=6, use_templates=True)
            found_ids = [item.id for item in citations]
        else:
            rows = knowledge.review_sources(corpus.entries, [case["query_or_excerpt"]], digest, semantic=True)
            found_ids = [row.requirement_id for row in rows]

        top1 = bool(found_ids[:1] and found_ids[0] in expected)
        top3 = bool(set(found_ids[:3]) & expected)
        hit_any = bool(set(found_ids) & expected)
        hits_top1 += int(top1)
        hits_top3 += int(top3)
        hits_all += int(hit_any)
        results.append({
            "id": case["id"],
            "mode": case["mode"],
            "document": case["document"],
            "description": case["description"],
            "expected_any": case["expected_any"],
            "found": found_ids,
            "hit_top1": top1,
            "hit_top3": top3,
            "hit_any": hit_any,
        })

    total = max(len(cases), 1)
    return {
        "total_cases": len(cases),
        "hit_at_1": round(hits_top1 / total, 4),
        "recall_at_3": round(hits_top3 / total, 4),
        "hit_any_rate": round(hits_all / total, 4),
        "hits_top1": hits_top1,
        "hits_top3": hits_top3,
        "hits_any": hits_all,
        "cases": results,
    }


def run_live_review(docs_dir: Path, port: int, filenames: list[str]) -> list[dict]:
    base = f"http://127.0.0.1:{port}/api/v1"
    dialog = str(uuid4())
    boundary = b"----FSTECTestBoundary117"

    def multipart(content: bytes, filename: str) -> bytes:
        return b"".join([
            b"--", boundary, b"\r\n",
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"),
            b"Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n",
            content, b"\r\n--", boundary, b"--\r\n",
        ])

    def call(method: str, path: str, data: bytes | None = None, content_type: str = "application/json") -> tuple[int, dict | None]:
        req = Request(base + path, data=data, method=method, headers={
            "X-Dialog-Id": dialog,
            "X-Inspector-Action": "1",
            "Content-Type": content_type,
        })
        try:
            with urlopen(req, timeout=240) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except HTTPError as err:
            raw = err.read()
            return err.code, (json.loads(raw) if raw else {"detail": str(err)})

    live_results = []
    try:
        for name in filenames:
            file_path = docs_dir / name
            up_status, doc = call(
                "POST", "/documents",
                multipart(file_path.read_bytes(), name),
                "multipart/form-data; boundary=" + boundary.decode("ascii"),
            )
            if up_status != 201 or not doc:
                live_results.append({"filename": name, "upload_status": up_status, "error": doc})
                continue

            started = perf_counter()
            rev_status, reply = call(
                "POST", "/chat/messages",
                json.dumps({"question": "Разбор документа", "document_ids": [doc["id"]]}).encode("utf-8"),
            )
            elapsed = round(perf_counter() - started, 2)
            review = (reply or {}).get("review") or {}
            live_results.append({
                "filename": name,
                "http": rev_status,
                "seconds": elapsed,
                "generated": (reply or {}).get("generated"),
                "schema_valid": bool((reply or {}).get("review")),
                "findings_count": len(review.get("findings", [])),
                "citations": [c["id"] for c in (reply or {}).get("citations", [])],
                "findings": review.get("findings", []),
                "answer_preview": ((reply or {}).get("answer") or "")[:400],
            })
    finally:
        call("DELETE", f"/chat/dialogs/{dialog}")
    return live_results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Also run live review via local API")
    parser.add_argument("--port", type=int, default=8001, help="Local API port for --live")
    options = parser.parse_args()

    docs_dir = ROOT / "data" / "test_documents"
    cases = json.loads((docs_dir / "eval_cases.json").read_text(encoding="utf-8"))
    doc_summary = check_documents(docs_dir)
    retrieval_summary = evaluate_retrieval(cases)

    report: dict = {
        "documents": doc_summary,
        "retrieval_eval": retrieval_summary,
    }
    print(
        f"Docs extracted: {len(doc_summary)} | "
        f"Eval cases: {retrieval_summary['total_cases']} | "
        f"Hit@1={retrieval_summary['hits_top1']}/{retrieval_summary['total_cases']} ({retrieval_summary['hit_at_1']:.0%}) | "
        f"Recall@3={retrieval_summary['hits_top3']}/{retrieval_summary['total_cases']} ({retrieval_summary['recall_at_3']:.0%})"
    )
    for row in retrieval_summary["cases"]:
        mark = "OK" if row["hit_any"] else "MISS"
        print(f"  [{mark}] {row['id']}: expected={row['expected_any']} found={row['found']}")

    if options.live:
        live = run_live_review(
            docs_dir,
            options.port,
            ["01_tech_passport_gis_k3.docx", "04_reglament_backup_vuln_updates.docx"],
        )
        report["live_review"] = live
        for item in live:
            print(
                f"  [LIVE] {item['filename']}: http={item.get('http')} time={item.get('seconds')}s "
                f"generated={item.get('generated')} findings={item.get('findings_count')} "
                f"citations={item.get('citations')}"
            )

    out_path = ROOT / "reports" / "EVAL_TEST_DOCUMENTS.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved report: {out_path}")


if __name__ == "__main__":
    main()
