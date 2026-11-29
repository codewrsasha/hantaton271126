"""Measure retrieval on a small developer-labelled corpus; no user files are read."""
import argparse
import json
from math import log2
from statistics import mean
from time import perf_counter

from .. import ollama
from ..config import ROOT
from ..modules import knowledge as kb
from ..modules.knowledge import retrieval, vector_index
from ..modules.requirements import catalog

CASES = [
    ("пункт 55.", "FSTEC117-MAIN-055"),
    ("приложение пункт 10", "FSTEC117-APP-010"),
    ("FSTEC117-MAIN-036", "FSTEC117-MAIN-036"),
    ("проверки восстановления значимых функций из резервных копий", "FSTEC117-MAIN-055"),
    ("необходимость разработки модели угроз", "FSTEC117-MAIN-036"),
    ("утверждение акта классификации оператором", "FSTEC117-APP-010"),
]


def collect(model, cases, entries):
    started = perf_counter()
    documents = [kb.normalized(row) for row in entries]
    vectors = []
    for offset in range(0, len(documents), 6):
        result = ollama.request("/api/embed", payload={"model": model, "input": documents[offset:offset + 6]}, timeout=120)
        vectors.extend(vector_index.normalized_vector(item) for item in result["embeddings"])
    index_seconds = perf_counter() - started
    rows = []
    for query, expected in cases:
        started = perf_counter()
        response = ollama.request("/api/embed", payload={"model": model, "input": query}, timeout=120)
        unit = vector_index.normalized_vector(response["embeddings"][0])
        dense = [key for _, key in sorted(
            (-sum(a * b for a, b in zip(unit, vector, strict=True)), row.requirement_id)
            for row, vector in zip(entries, vectors, strict=True)
        )[:12]]
        search = kb.rankings(entries, query, semantic=False)
        hybrid = retrieval.Ranking(search.exact, search.sparse, dense if not search.exact else []).fused()
        rows.append({"query": query, "expected": expected, "seconds": round(perf_counter() - started, 4),
                     "dense": dense[:10], "hybrid": hybrid[:10], "sparse_exact": search.fused()[:10]})
    metrics = {}
    for strategy in ("dense", "hybrid", "sparse_exact"):
        ranks = [row[strategy].index(row["expected"]) + 1 if row["expected"] in row[strategy] else 0 for row in rows]
        metrics[strategy] = {"recall_at_10": mean(bool(rank) for rank in ranks),
                             "precision_at_10": mean(bool(rank) / 10 for rank in ranks),
                             "mrr_at_10": mean(1 / rank if rank else 0 for rank in ranks),
                             "ndcg_at_10": mean(1 / log2(rank + 1) if rank else 0 for rank in ranks)}
    return {"index_seconds": round(index_seconds, 2), "dimensions": len(vectors[0]),
            "mean_query_seconds": mean(row["seconds"] for row in rows), "metrics": metrics, "cases": rows}


def compare_reranking(report):
    for output in report["results"].values():
        if "cases" not in output:
            continue
        entries = {row.requirement_id: retrieval.tokenize(kb.normalized(row)) for row in catalog().entries}
        for row in output["cases"]:
            query = row["query"]
            exact = retrieval.POINT.search(query.casefold()) or retrieval.IDENTIFIER.search(query)
            words = retrieval.tokenize(query)
            for linked, strategy in ((False, "rerank"), (True, "rerank_with_links")):
                ranked = []
                for rank, identifier in enumerate(row["hybrid"], 1):
                    coverage = len(words.keys() & entries[identifier].keys()) / max(len(words), 1)
                    card = kb.PLAYBOOKS.get(identifier) if linked else None
                    card_coverage = 0.0
                    if card is not None:
                        card_words = retrieval.tokenize(" ".join((card["pattern"], card["question"], *card["evidence"])))
                        card_coverage = len(words.keys() & card_words.keys()) / max(len(words), 1)
                    score = -rank if exact else coverage + 0.25 / rank + 0.15 * card_coverage
                    ranked.append((-score, rank, identifier))
                row[strategy] = [identifier for _, _, identifier in sorted(ranked)]
        for strategy in ("rerank", "rerank_with_links"):
            ranks = [row[strategy].index(row["expected"]) + 1 if row["expected"] in row[strategy] else 0
                     for row in output["cases"]]
            output["metrics"][strategy] = {
                "recall_at_10": mean(bool(rank) for rank in ranks),
                "precision_at_10": mean(bool(rank) / 10 for rank in ranks),
                "mrr_at_10": mean(1 / rank if rank else 0 for rank in ranks),
                "ndcg_at_10": mean(1 / log2(rank + 1) if rank else 0 for rank in ranks),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rerank-existing", action="store_true", help="Replay reranking against saved candidates")
    options = parser.parse_args()
    path = ROOT / "reports" / "RETRIEVAL_BENCHMARK.json"
    if options.rerank_existing:
        report = json.loads(path.read_text(encoding="utf-8"))
        compare_reranking(report)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return
    entries = kb.active(catalog().entries)
    results = {}
    for model in (kb.EMBEDDING_MODEL, "bge-m3:latest"):
        try:
            results[model] = collect(model, CASES, entries)
        except (ollama.ModelError, TimeoutError, ValueError, KeyError) as error:
            results[model] = {"error": str(error)}
        print(model, results[model].get("metrics", results[model].get("error")), flush=True)
    path.parent.mkdir(exist_ok=True)
    report = {"label_source": "developer smoke cases; expert validation pending", "results": results}
    compare_reranking(report)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
