import hashlib
import json

import httpx
import pytest
from PIL import Image

from agent.bank_search import transcribe as module
from agent.bank_search.corpus import CorpusError, read_documents
from agent.bank_search.transcribe import VisionReader, transcribe, write_transcript


@pytest.fixture
def scanned_pdf(tmp_path):
    """Как PDF кейса: на каждой странице одна картинка-скан и никакого текста."""
    pages = [Image.new("RGB", (120, 170), color) for color in ("white", "lightgray")]
    path = tmp_path / "Report.pdf"
    pages[0].save(path, save_all=True, append_images=pages[1:])
    return path


def gateway(answers, seen=None):
    """Шлюз отвечает по очереди заданными (finish_reason, текст)."""
    replies = iter(answers)

    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        reason, text = next(replies)
        return httpx.Response(
            200, json={"choices": [{"finish_reason": reason, "message": {"content": text}}]}
        )

    client = httpx.Client(transport=httpx.MockTransport(handle))
    return VisionReader(client, base_url="https://gateway.test/v1", api_key="k", model="m")


def test_transcript_has_the_page_markers_the_corpus_checks(scanned_pdf):
    text = transcribe(scanned_pdf, 2, lambda image: f"Текст страницы, {len(image) > 0}")
    write_transcript(scanned_pdf, text)
    catalog = [
        {
            "source_id": "BANK_TEST_P1",
            "provenance": {
                "original_file": scanned_pdf.name,
                "original_sha256": hashlib.sha256(scanned_pdf.read_bytes()).hexdigest(),
            },
            "page_count": 2,
        }
    ]

    (document,) = read_documents(scanned_pdf.parent, catalog)

    assert [page["text"] for page in document["pages"]] == ["Текст страницы, True"] * 2


def test_page_count_must_match_the_registry(scanned_pdf):
    with pytest.raises(CorpusError, match="страниц 2, в реестре 3"):
        transcribe(scanned_pdf, 3, lambda image: "текст")


REAL_PAGE = (
    "ЦБ РФ принял решение взять паузу и оставить ставку неизменной на уровне 14,0%. "
    "Формально сигнал пресс-релиза остался нейтральным, однако на пресс-конференции глава "
    "регулятора пояснила, что совет директоров обсуждал только вариант паузы. Индекс базовой "
    "инфляции без туризма с июня по июль вырос с 5,7% до 7,6%, что говорит о переносе "
    "временного ценового шока на устойчивые компоненты. Проинфляционные риски связаны с "
    "более продолжительным дефицитом производственных мощностей.\n"
    "| Показатель | 2025 | 2026П |\n|---|---|---|\n| Ставка, конец года | 16,0% | 13,5% |"
)
LOOPED_PAGE = "Таблица 1: Ключевые показатели\n" + "| Инфляция | ** |\n" * 60 + "*?" * 200


def test_looping_answer_is_asked_again_without_chart_details(monkeypatch):
    monkeypatch.setattr(module, "ATTEMPT_PAUSE", 0)
    seen = []
    reader = gateway([("length", "| | | |"), ("stop", LOOPED_PAGE), ("stop", REAL_PAGE)], seen)

    assert reader(b"jpeg") == REAL_PAGE
    prompts = [request["messages"][0]["content"][0]["text"] for request in seen]
    assert prompts == [module.PROMPT, module.STRICT_PROMPT, module.STRICT_PROMPT]
    # С нулевой температурой модель зацикливается одинаково — повтор идёт с небольшой.
    assert seen[0]["temperature"] == 0 and seen[1]["temperature"] > 0
    assert seen[0]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg")


def test_answer_with_broken_characters_is_asked_again(monkeypatch):
    monkeypatch.setattr(module, "ATTEMPT_PAUSE", 0)
    reader = gateway([("stop", "Ставка " + chr(0xFFFD) + " 14%"), ("stop", REAL_PAGE)])

    assert reader(b"jpeg") == REAL_PAGE


def test_transcript_from_an_earlier_run_is_kept_only_without_looping_pages(scanned_pdf):
    transcript = scanned_pdf.with_suffix(".txt")
    page = "--- Страница {} из 2 ---\n{}\n\n"

    transcript.write_text(page.format(1, REAL_PAGE) + page.format(2, REAL_PAGE), encoding="utf-8")
    assert module.transcript_is_sound(scanned_pdf, 2)
    transcript.write_text(page.format(1, REAL_PAGE) + page.format(2, LOOPED_PAGE), encoding="utf-8")
    assert not module.transcript_is_sound(scanned_pdf, 2)
    assert not module.transcript_is_sound(scanned_pdf, 3)


def test_page_that_never_finishes_names_its_file_and_number(monkeypatch, scanned_pdf):
    monkeypatch.setattr(module, "ATTEMPT_PAUSE", 0)
    reader = gateway([("length", "…")] * len(module.ATTEMPTS) * 2)

    with pytest.raises(CorpusError, match=r"Report\.pdf, страница \d: .*length"):
        transcribe(scanned_pdf, 2, reader)
