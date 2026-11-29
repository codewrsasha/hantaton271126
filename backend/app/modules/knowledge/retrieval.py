"""BM25, cosine ranking and reciprocal rank fusion for the public requirements."""
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from math import log

from ..analysis.matching import terms

POINT = re.compile(r"(?<!\w)(?:(?:под)?пункт(?:а|у|е|ом)?\s+|п\.\s*)(\d+(?:\.\d+)*)(?!\w|\.\d)")
IDENTIFIER = re.compile(r"\bFSTEC117-[A-Z]+-\d+\b", re.I)
TOKEN = re.compile(r"[\w-]+")
STOP = {"приказ", "пункт", "требования", "фстэк", "найди", "покажи", "какие", "документ"}


def tokenize(value: str) -> Counter:
    return Counter(term for word in TOKEN.findall(value.casefold())
                   for term in terms(word) - STOP)


@lru_cache(maxsize=4)
def sparse_index(rows: tuple[tuple[str, str], ...]):
    documents = {identifier: tokenize(value) for identifier, value in rows}
    lengths = {identifier: counts.total() for identifier, counts in documents.items()}
    frequency = Counter(term for counts in documents.values() for term in counts)
    average = sum(lengths.values()) / max(len(lengths), 1) or 1
    idf = {term: log(1 + (len(rows) - count + .5) / (count + .5)) for term, count in frequency.items()}
    postings: dict[str, list[tuple[str, float]]] = {}
    for identifier, counts in documents.items():
        normalization = 1.2 * (0.25 + 0.75 * lengths[identifier] / average)
        for term, count in counts.items():
            weight = idf[term] * count * 2.2 / (count + normalization)
            postings.setdefault(term, []).append((identifier, weight))
    return postings


def bm25(rows: tuple[tuple[str, str], ...], query: str, limit: int) -> list[str]:
    postings = sparse_index(rows)
    scores = Counter()
    for term in sorted(tokenize(query)):
        for identifier, weight in postings.get(term, ()):
            scores[identifier] += weight
    return sorted(scores, key=lambda identifier: (-scores[identifier], identifier))[:limit]


@dataclass
class Ranking:
    exact: list[str]
    sparse: list[str]
    dense: list[str]

    def fused(self) -> list[str]:
        scores = Counter()
        for ranking in (self.sparse, self.dense):
            for rank, identifier in enumerate(ranking, 1):
                scores[identifier] += 1 / (10 + rank)
        exact = set(self.exact)
        return self.exact + sorted(scores.keys() - exact, key=lambda key: (-scores[key], key))
