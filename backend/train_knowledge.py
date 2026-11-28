"""Train and evaluate the local ranking head, using only the checked-in corpus and loopback Ollama."""
import json
import math
import random
from hashlib import sha256
from pathlib import Path

from app import ollama
from app.modules.requirements import catalog
from app.modules.requirements import retrieval as search

QUESTIONS = Path(search.__file__).with_name("learning_queries.json")


def batches(texts, path):
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    missing = list(dict.fromkeys(text for text in texts if text not in cache))
    for start in range(0, len(missing), 8):
        batch = missing[start:start + 8]
        cache.update(zip(batch, search.encode(batch, timeout=180)))
        write(path, cache)
    return [cache[text] for text in texts]


def train(groups, rng):
    weights = [[rng.uniform(-0.5, 0.5) for _ in range(4)] for _ in range(search.WIDTH)]
    output = [rng.uniform(-0.5, 0.5) for _ in range(search.WIDTH + 1)]
    samples = []
    for features, target in groups:
        if target is not None:
            samples.append((features[target], 1))
        negatives = sorted((i for i in range(len(features)) if i != target), key=lambda i: -features[i][0])
        samples.extend((features[i], 0) for i in negatives[:3])
    for _ in range(110):
        rng.shuffle(samples)
        for features, label in samples:
            units = search.hidden(features, weights)
            logit = sum(value * weight for value, weight in zip((*units, 1.0), output))
            error = (1 / (1 + math.exp(-logit)) - label) * (3 if label else 1) * 0.035
            for i, unit in enumerate(units):
                signal = error * output[i] * (1 - unit * unit)
                for j, value in enumerate((*features, 1.0)):
                    weights[i][j] -= signal * value
                output[i] -= error * unit
            output[-1] -= error
    return weights, output


def evaluate(groups, values, threshold):
    hits = reciprocal = abstentions = positive = negative = 0
    for features, target in groups:
        scores = [values(row) for row in features]
        candidates = [i for i in sorted(range(len(scores)), key=lambda i: -scores[i]) if scores[i] >= threshold]
        if target is None:
            negative += 1
            abstentions += not candidates
        else:
            positive += 1
            if target in candidates[:3]:
                hits += 1
                reciprocal += 1 / (1 + candidates.index(target))
    return {"recall_at_3": round(hits / positive, 4), "mrr_at_3": round(reciprocal / positive, 4),
            "out_of_scope_abstentions": abstentions, "out_of_scope_total": negative,
            "in_scope_total": positive}


def write(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(path)


def main():
    source = catalog()
    path = search.INDEX
    path.parent.mkdir(parents=True, exist_ok=True)
    dataset = json.loads(raw := QUESTIONS.read_text(encoding="utf-8"))
    rows = source.entries
    ids = [row.requirement_id for row in rows]
    splits = {}
    for name in ("train", "test"):
        splits[name] = [(question, ids.index("FSTEC117-" + key)) for key, questions in dataset[name].items()
                        for question in questions]
        splits[name].extend((question, None) for question in dataset[name + "_out_of_scope"])
    generated = [(search.clean(row.requirement_text).split(".")[0][:220], i) for i, row in enumerate(rows)
                 if i not in {target for _, target in splits["test"]}]
    manual_count = len(splits["train"])
    splits["train"].extend(generated)
    print(f"Indexing {len(rows)} clauses...", flush=True)
    cache = path.with_name(f"embedding-cache-v1-{ollama.EMBEDDING_SIZE}.json")
    vectors = batches([search.clean(row.requirement_text)[:900] for row in rows], cache)
    corpus = search.Corpus(rows, vectors)
    groups = {}
    for split, items in splits.items():
        print(f"Encoding {len(items)} {split} queries...", flush=True)
        encoded = batches([search.query_text(question) for question, _ in items], cache)
        groups[split] = [(corpus.features(question, vector), target)
                         for (question, target), vector in zip(items, encoded)]
    weights, output = train(groups["train"], random.Random(117))

    def prediction(row):
        return search.score(row, weights, output)

    def objective(cut):
        result = evaluate(groups["train"][:manual_count], prediction, cut)
        return result["recall_at_3"] + result["out_of_scope_abstentions"] / result["out_of_scope_total"]

    threshold = max((n / 100 for n in range(15, 86)), key=lambda cut: (objective(cut), -cut))
    report = {
        "catalog_sha256": source.revision.sha256, "questions_sha256": sha256(raw.encode()).hexdigest(),
        "embedding_model": ollama.EMBEDDING_MODEL, "clauses": len(rows), "train_queries": len(splits["train"]),
        "generated_from_catalog": len(generated), "test_queries": len(splits["test"]), "threshold": threshold,
        "before": evaluate(groups["test"], lambda row: row[1], 1e-9),
        "after": evaluate(groups["test"], prediction, threshold),
    }
    write(path.with_name("evaluation.json"), report)
    if report["after"]["recall_at_3"] < report["before"]["recall_at_3"]:
        raise SystemExit("The trained ranking head did not match the lexical baseline.")
    write(path, {"version": search.INDEX_VERSION, "model": ollama.EMBEDDING_MODEL, "sha256": source.revision.sha256,
                 "ids": ids, "vectors": vectors, "weights": weights, "output": output, "threshold": threshold})
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
