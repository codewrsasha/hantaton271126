import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from ... import ollama
from ...config import ROOT
from ...contracts import Requirement
from ..analysis.matching import terms

INDEX = ROOT / "data" / "knowledge" / "index.json"
INDEX_VERSION = 1
WIDTH = 6
HYPERLINK = re.compile(r'HYPERLINK\s+"https?://[^"]+"\s*')
STOP = {"приказ", "пункт", "требования", "фстэк", "найди", "покажи", "какие", "документ"}


def clean(text: str) -> str:
    return HYPERLINK.sub("", text)


def query_text(question: str) -> str:
    return "Instruct: Retrieve the Russian regulatory requirements relevant to the question.\nQuery: " + question


def encode(texts: list[str], *, timeout: int = 30) -> list[list[float]]:
    vectors = ollama.embed(texts, timeout=timeout)
    result = []
    for vector in vectors:
        if (not isinstance(vector, list) or len(vector) != ollama.EMBEDDING_SIZE
                or not all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector)):
            raise ollama.ModelError("Некорректный вектор поиска.")
        length = math.sqrt(sum(value * value for value in vector))
        if not length:
            raise ollama.ModelError("Пустой вектор поиска.")
        result.append([value / length for value in vector])
    return result


class Corpus:
    def __init__(self, rows: list[Requirement], vectors: list[list[float]]) -> None:
        self.rows = rows
        self.vectors = vectors
        self.words = [terms(clean(row.requirement_text)) for row in rows]
        self.prefixes = [{word[:5] for word in words} for words in self.words]
        self.frequencies = Counter(prefix for prefixes in self.prefixes for prefix in prefixes)

    def features(self, question: str, vector: list[float]) -> list[tuple[float, float, float]]:
        words = terms(question) - STOP
        prefixes = {word[:5] for word in words}
        idf = {prefix: math.log1p(len(self.rows) / (1 + self.frequencies[prefix])) for prefix in prefixes}
        total_weight = sum(idf.values()) or 1
        return [
            (sum(left * right for left, right in zip(vector, candidate)),
             len(words & row_words) / (len(words) or 1),
             sum(idf[prefix] for prefix in prefixes & row_prefixes) / total_weight)
            for candidate, row_words, row_prefixes in zip(self.vectors, self.words, self.prefixes)
        ]


def hidden(features: tuple[float, float, float], weights: list[list[float]]) -> list[float]:
    return [math.tanh(sum(value * weight for value, weight in zip((*features, 1.0), unit))) for unit in weights]


def score(features: tuple[float, float, float], weights: list[list[float]], output: list[float]) -> float:
    logit = sum(value * weight for value, weight in zip((*hidden(features, weights), 1.0), output))
    return features[0] + 0.08 * features[2] + 0.035 * math.tanh(logit / 2)


@lru_cache(maxsize=2)
def load(stamp: int, catalog_sha: str, ids: tuple[str, ...]) -> dict | None:
    try:
        index = json.loads(INDEX.read_text(encoding="utf-8"))
        if (index["version"] != INDEX_VERSION or index["model"] != ollama.EMBEDDING_MODEL
                or index["sha256"] != catalog_sha or tuple(index["ids"]) != ids):
            return None
        vectors, weights, output = index["vectors"], index["weights"], index["output"]
        if (len(vectors) != len(ids) or any(len(row) != ollama.EMBEDDING_SIZE for row in vectors)
                or len(weights) != WIDTH or any(len(unit) != 4 for unit in weights) or len(output) != WIDTH + 1):
            return None
        if (not math.isfinite(index["threshold"])
                or not all(math.isfinite(value) for row in (*vectors, *weights, output) for value in row)):
            return None
        return index
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ranked(question: str, rows: list[Requirement], catalog_sha: str) -> list[Requirement] | None:
    try:
        stamp = INDEX.stat().st_mtime_ns
        index = load(stamp, catalog_sha, tuple(row.requirement_id for row in rows))
        if index is None:
            return None
        vector = encode([query_text(question)], timeout=5)[0]
    except (OSError, TimeoutError, ollama.ModelError):
        return None
    features = Corpus(rows, index["vectors"]).features(question, vector)
    ordered = sorted(((score(feature, index["weights"], index["output"]), i)
                      for i, feature in enumerate(features)), key=lambda item: -item[0])
    return [rows[i] for value, i in ordered[:3] if value >= index["threshold"]]
