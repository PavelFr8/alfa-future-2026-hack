from datetime import date

import pytest

from apps.summaries.application.wording import agree, count, day_month, in_outlets, shorten


@pytest.mark.parametrize(
    ("number", "text"),
    [(1, "1 статья"), (3, "3 статьи"), (5, "5 статей"), (11, "11 статей"), (21, "21 статья")],
)
def test_count_picks_the_right_word_form(number, text):
    assert count(number, "статья", "статьи", "статей") == text


def test_verb_agrees_with_the_number():
    assert agree(1, "Найдена", "Найдено") == "Найдена"
    assert agree(11, "Найдена", "Найдено") == "Найдено"
    assert agree(21, "Найдена", "Найдено") == "Найдена"


def test_outlets_and_dates_read_naturally():
    assert in_outlets(1) == "в 1 издании"
    assert in_outlets(34) == "в 34 изданиях"
    assert day_month(date(2026, 10, 22)) == "22 октября"


def test_shorten_cuts_on_a_word_boundary():
    assert shorten("Что будет с курсом рубля до конца года?", 20) == "Что будет с курсом…"
    assert shorten("Коротко", 20) == "Коротко"
