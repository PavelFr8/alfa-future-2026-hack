"""Transcribe the scanned bank PDFs page by page with the case's vision model.

The case PDFs are scans without a text layer, while search and quote checks read the
`<pdf>.txt` transcript next to each file. Preparation creates missing transcripts once;
user requests never call the vision model.
"""

import base64
import io
import os
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

from agent.bank_search.corpus import PAGE, CorpusError

VISION_MODEL = "qwen/qwen3-vl-30b-a3b-instruct"
# Real pages take 1.5-2.5 thousand tokens; a looping answer is cut off sooner and cheaper.
PAGE_TOKENS = 4000
# Real pages of the case PDFs compress to 0.26-0.39 of their size, looping ones to ~0.13.
MIN_COMPRESSION_RATIO = 0.2
SHORT_PAGE_CHARS = 500
# A dense page takes the model about 45 s; four at a time keep 64 pages near ten minutes.
PARALLEL_PAGES = 4
PROMPT = (
    "Перепиши дословно весь текст этой страницы аналитического отчёта Альфа-Банка: "
    "заголовки, абзацы, сноски. Таблицы — построчно, ячейки через « | ». У графиков выпиши "
    "только заголовок, подписи осей и легенду, значения точек и столбцов не перечисляй. "
    "Числа, даты, проценты и единицы переноси точно как на странице. "
    "Ничего не добавляй, не пересказывай и не переводи. Выведи только текст страницы."
)
STRICT_PROMPT = (
    "Перепиши дословно текст этой страницы аналитического отчёта Альфа-Банка: заголовки, "
    "абзацы, сноски и таблицы (таблицы построчно, ячейки через « | »). Графики не "
    "расшифровывай: для каждого напиши одну строку «График: <заголовок>». Числа, даты и "
    "проценты переноси точно. Ничего не добавляй и не пересказывай. Выведи только текст."
)
# The model sometimes loops on a chart, turning it into an endless "| | |" table, and with
# temperature 0 it loops the same way every time. Later attempts skip chart details and
# add a little randomness; a repetition penalty is not used — it breaks real tables.
ATTEMPTS = (
    (PROMPT, 0),
    (STRICT_PROMPT, 0.3),
    (STRICT_PROMPT, 0.5),
    (STRICT_PROMPT, 0.3),
    (STRICT_PROMPT, 0.5),
)
ATTEMPT_PAUSE = 1


def page_images(pdf: Path) -> list[bytes]:
    """Each page of a case PDF is one scanned image; it is sent as JPEG."""
    from pypdf import PdfReader

    images = []
    for number, page in enumerate(PdfReader(pdf).pages, 1):
        scans = [item.image for item in page.images]
        if not scans:
            raise CorpusError(f"{pdf.name}: на странице {number} нет скана.")
        scan = max(scans, key=lambda image: image.width * image.height).convert("RGB")
        buffer = io.BytesIO()
        scan.save(buffer, format="JPEG", quality=90)
        images.append(buffer.getvalue())
    return images


class VisionReader:
    """Reads one page image through the OpenAI-compatible gateway of the case."""

    def __init__(self, client: httpx.Client, *, base_url: str, api_key: str, model: str):
        self.client = client
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.model = model

    def __call__(self, image: bytes) -> str:
        picture = "data:image/jpeg;base64," + base64.b64encode(image).decode()
        problem = "нет ответа"
        for attempt, (prompt, temperature) in enumerate(ATTEMPTS):
            if attempt:
                time.sleep(ATTEMPT_PAUSE)
            request = {
                "model": self.model,
                "temperature": temperature,
                "max_tokens": PAGE_TOKENS,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": picture}},
                        ],
                    }
                ],
            }
            try:
                response = self.client.post(
                    self.url, headers={"Authorization": f"Bearer {self.api_key}"}, json=request
                )
                if response.is_success:
                    choice = response.json()["choices"][0]
                    text = (choice["message"]["content"] or "").strip()
                    if choice.get("finish_reason") != "stop":
                        problem = f"ответ не завершён ({choice.get('finish_reason')})"
                    elif not text or "\ufffd" in text:
                        problem = "пустой или повреждённый текст"
                    elif looping(text):
                        problem = "текст зациклился"
                    else:
                        return text
                else:
                    problem = f"HTTP {response.status_code}"
            except (httpx.HTTPError, ValueError, KeyError, IndexError) as error:
                problem = type(error).__name__
        raise CorpusError(f"модель распознавания не прочитала страницу: {problem}")


def looping(text: str) -> bool:
    """Repeated blocks compress far better than any real page."""
    data = text.encode("utf-8")
    return len(text) > SHORT_PAGE_CHARS and len(zlib.compress(data, 9)) / len(data) < (
        MIN_COMPRESSION_RATIO
    )


def transcript_is_sound(pdf: Path, page_count: int) -> bool:
    """A transcript from an earlier run counts only with all pages and no looping one."""
    path = pdf.with_suffix(".txt")
    if not path.is_file():
        return False
    raw = path.read_text(encoding="utf-8")
    markers = list(PAGE.finditer(raw))
    if [int(marker[1]) for marker in markers] != list(range(1, page_count + 1)):
        return False
    ends = [marker.start() for marker in markers[1:]] + [len(raw)]
    pages = (raw[marker.end() : end].strip() for marker, end in zip(markers, ends, strict=True))
    return not any(looping(text) for text in pages)


def transcribe(pdf: Path, page_count: int, read_page) -> str:
    """The whole transcript in the page format that corpus.read_documents checks."""
    images = page_images(pdf)
    if len(images) != page_count:
        raise CorpusError(f"{pdf.name}: страниц {len(images)}, в реестре {page_count}.")

    def read(numbered: tuple[int, bytes]) -> str:
        number, image = numbered
        try:
            return read_page(image)
        except CorpusError as error:
            raise CorpusError(f"{pdf.name}, страница {number}: {error}") from None

    with ThreadPoolExecutor(PARALLEL_PAGES) as pool:
        texts = list(pool.map(read, enumerate(images, 1)))
    return "".join(
        f"--- Страница {number} из {page_count} ---\n{text}\n\n"
        for number, text in enumerate(texts, 1)
    )


def write_transcript(pdf: Path, text: str) -> Path:
    """Replace atomically: an interrupted run never leaves half a transcript."""
    target = pdf.with_suffix(".txt")
    with NamedTemporaryFile("w", encoding="utf-8", dir=pdf.parent, delete=False) as handle:
        handle.write(text)
    # A temporary file is private; the backend reads it under another user in Docker.
    Path(handle.name).chmod(0o644)
    os.replace(handle.name, target)
    return target
