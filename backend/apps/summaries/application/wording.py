"""Русские числительные и даты для текстов шагов и сводки."""

from datetime import date

MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)  # fmt: skip


def plural(number: int, one: str, few: str, many: str) -> str:
    """plural(3, "статья", "статьи", "статей") → "статьи"."""
    number = abs(number) % 100
    if 11 <= number <= 19:
        return many
    if number % 10 == 1:
        return one
    if 2 <= number % 10 <= 4:
        return few
    return many


def count(number: int, one: str, few: str, many: str) -> str:
    """count(21, "статья", "статьи", "статей") → "21 статья"."""
    return f"{number} {plural(number, one, few, many)}"


def agree(number: int, singular: str, other: str) -> str:
    """Глагол в лад с числом: agree(21, "Найдена", "Найдено") + " 21 статья"."""
    return singular if number % 10 == 1 and number % 100 != 11 else other


def in_outlets(number: int) -> str:
    """«в 1 издании», «в 2 изданиях», «в 21 издании»."""
    return f"в {number} {plural(number, 'издании', 'изданиях', 'изданиях')}"


def day_month(value: date) -> str:
    return f"{value.day} {MONTHS[value.month - 1]}"


def lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,.;:?!") + "…"
