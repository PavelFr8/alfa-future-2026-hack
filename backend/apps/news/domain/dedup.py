"""Склейка заметок разных изданий об одном и том же событии."""

import re
from collections import defaultdict
from datetime import datetime, timedelta

SIMILARITY_THRESHOLD = 0.5
STORY_WINDOW = timedelta(days=3)
STEM_LENGTH = 5
STOPWORDS = frozenset(
    {
        "для", "что", "как", "это", "при", "под", "над", "без", "после", "года", "году",
        "его", "она", "они", "все", "уже", "так", "также", "более", "чем", "где", "когда",
    }
)  # fmt: skip
WORD = re.compile(r"[0-9a-zа-я%]+")


def meaningful_words(text: str) -> list[str]:
    words = WORD.findall(text.lower().replace("ё", "е"))
    return [word for word in words if (len(word) > 2 or word.isdigit()) and word not in STOPWORDS]


def stem(word: str) -> str:
    """Грубая замена стеммингу: «ставка», «ставку» → «ставк», «Китай», «Китая» → «кита».

    У коротких слов отбрасываем последнюю букву — обычно это окончание. Числа не трогаем.
    """
    if any(char.isdigit() for char in word):
        return word
    return word[: max(3, min(STEM_LENGTH, len(word) - 1))]


def title_tokens(title: str) -> frozenset[str]:
    return frozenset(stem(word) for word in meaningful_words(title))


def similarity(first: frozenset[str], second: frozenset[str]) -> float:
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


class ClusterIndex:
    """Известные события: по словам заголовка находит событие, к которому относится статья."""

    def __init__(self) -> None:
        self._stories: list[tuple[str, frozenset[str], datetime]] = []
        self._positions_by_token: dict[str, list[int]] = defaultdict(list)

    def add(self, story_id: str, tokens: frozenset[str], published_at: datetime) -> None:
        position = len(self._stories)
        self._stories.append((story_id, tokens, published_at))
        for token in tokens:
            self._positions_by_token[token].append(position)

    def find(self, tokens: frozenset[str], published_at: datetime) -> str | None:
        # Сравниваем только с заголовками, у которых есть хотя бы одно общее слово.
        positions = {pos for token in tokens for pos in self._positions_by_token.get(token, ())}
        best_story, best_score = None, 0.0
        for position in positions:
            story_id, story_tokens, story_time = self._stories[position]
            if abs(published_at - story_time) > STORY_WINDOW:
                continue
            score = similarity(tokens, story_tokens)
            if score >= SIMILARITY_THRESHOLD and score > best_score:
                best_story, best_score = story_id, score
        return best_story
