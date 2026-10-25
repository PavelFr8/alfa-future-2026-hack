"""BM25 and reciprocal rank fusion over an in-memory Russian-language corpus."""

import math
import re
from collections import Counter
from threading import Lock

import snowballstemmer

STOP = frozenset(
    "а без более бы был была были было быть в во вот все всего вы где да для до его ее если "
    "есть еще же за и из или их к как ко ли мы на над не ни но о об он она они от по под "
    "при с со так также то у уже что это этот этой эти the a an of in to and is are".split()
)
_STEMMER = snowballstemmer.stemmer("russian")
_STEMMER_LOCK = Lock()


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-zа-яё][a-zа-яё0-9-]+", text.casefold().replace("ё", "е"))
    # Snowball's Python implementation shares a mutable word buffer and cursor.
    with _STEMMER_LOCK:
        return _STEMMER.stemWords([w for w in words if w not in STOP])


class BM25:
    def __init__(self, texts: list[str]):
        self.rows = [Counter(tokens(t)) for t in texts]
        self.lengths = [sum(row.values()) for row in self.rows]
        self.average = sum(self.lengths) / max(1, len(texts)) or 1
        frequency = Counter(word for row in self.rows for word in row)
        self.idf = {
            word: math.log(1 + (len(texts) - count + 0.5) / (count + 0.5))
            for word, count in frequency.items()
        }

    def scores(self, query: str) -> list[float]:
        words = set(tokens(query))
        return [
            sum(
                self.idf.get(word, 0)
                * row[word]
                * 2.5
                / (row[word] + 1.5 * (0.25 + 0.75 * length / self.average))
                for word in words
                if row[word]
            )
            for row, length in zip(self.rows, self.lengths, strict=True)
        ]


def fuse(lexical: list[int], semantic: list[int], limit: int) -> list[int]:
    scores: Counter = Counter()
    for ranking in (lexical, semantic):
        for rank, index in enumerate(ranking, 1):
            scores[index] += 1 / (60 + rank)
    return sorted(scores, key=lambda i: (-scores[i], i))[:limit]
