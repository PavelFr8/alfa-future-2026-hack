# Сторонние компоненты

Перечень сторонних библиотек, образов, данных и сервисов, которые использует решение.
Точные версии библиотек — в `requirements.txt` и `requirements-dev.txt`.

## Библиотеки (runtime)

| Пакет | Лицензия | Зачем |
|---|---|---|
| Django | BSD-3-Clause | веб-фреймворк |
| langchain-core, langgraph, langgraph-checkpoint, langgraph-prebuilt, langgraph-sdk, langchain-protocol, langsmith | MIT | шаблоны запросов, Runnable и граф этапов анализа |
| pydantic, pydantic-core, annotated-types, typing-inspection, truststore | MIT | зависимости LangChain/LangGraph |
| jsonpatch, jsonpointer, uuid-utils, httpx2, httpcore2, zstandard | BSD-3-Clause | зависимости LangChain/LangGraph |
| requests, requests-toolbelt, tenacity, distro | Apache-2.0 | зависимости LangChain/LangGraph |
| sniffio | MIT OR Apache-2.0 | определение async runtime |
| orjson | MPL-2.0 AND (Apache-2.0 OR MIT) | сериализация зависимости графа |
| ormsgpack | Apache-2.0 OR MIT | сериализация состояния графа |
| xxhash | BSD-2-Clause | хеширование зависимости графа |
| websockets | BSD-3-Clause | зависимость клиента графа |
| djangorestframework | BSD-3-Clause | API |
| drf-spectacular | BSD-3-Clause | OpenAPI-схема и Swagger UI |
| uvicorn | BSD-3-Clause | ASGI-сервер |
| psycopg, psycopg-binary | LGPL-3.0-only | драйвер PostgreSQL |
| httpx, httpcore | BSD-3-Clause | HTTP-клиент парсера |
| feedparser | BSD-2-Clause | разбор RSS |
| trafilatura, courlan, htmldate | Apache-2.0 | извлечение текста статьи |
| justext | BSD-2-Clause | извлечение текста (зависимость trafilatura) |
| lxml, lxml-html-clean | BSD-3-Clause | разбор HTML |
| dateparser | BSD-3-Clause | даты (зависимость htmldate) |
| regex | Apache-2.0 AND CNRI-Python | зависимость dateparser |
| tld | MPL-1.1 OR GPL-2.0-only OR LGPL-2.1-or-later | разбор доменов (используется на условиях MPL-1.1) |
| certifi | MPL-2.0 | корневые сертификаты |
| python-dateutil | Apache-2.0 OR BSD-3-Clause | даты |
| asgiref, sqlparse, click, idna, babel, uritemplate | BSD-3-Clause (uritemplate: BSD-3-Clause OR Apache-2.0) | зависимости Django, DRF, uvicorn и httpx |
| h11, anyio, charset-normalizer, urllib3, tzlocal, pytz, six, attrs, jsonschema, jsonschema-specifications, referencing, rpds-py, pyyaml, inflection | MIT | транзитивные зависимости |
| typing_extensions, feedparser-sgmllib | PSF-2.0 | транзитивные зависимости |
| fastembed | Apache-2.0 | локальные эмбеддинги и cross-encoder без векторной БД |
| onnxruntime | MIT | CPU-инференс локальных моделей |
| pypdf | BSD-3-Clause | сканы страниц из PDF аналитики банка для распознавания |
| pillow | MIT-CMU | перекодирование сканов в JPEG перед распознаванием |
| PyJWT | MIT | проверка подписанной ссылки входа из интернет-банка |
| snowballstemmer | BSD-3-Clause | русский стемминг для BM25 |
| numpy | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | матрица векторов и локальное ранжирование |

## Локальные модели поиска

- [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small): MIT.
- [cross-encoder/mmarco-mMiniLMv2-L12-H384-v1](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1): Apache-2.0.

Используются закреплённые ревизии ONNX-весов и токенизаторов из репозиториев авторов.
Модели скачиваются только явной командой подготовки и не включаются в Git.
Точные ревизии и инструкции: [локальный поиск](backend/agent/bank_search/README.md).

## Инструменты разработки

| Пакет | Лицензия |
|---|---|
| ruff | MIT |
| pytest, pluggy, iniconfig | MIT |
| pytest-django | BSD-3-Clause |
| packaging | Apache-2.0 OR BSD-2-Clause |
| pygments | BSD-2-Clause |
| colorama | BSD-3-Clause |
| Node.js (встроенный тест-раннер для тестов фронта) | MIT |

## Шрифты и оформление

| Компонент | Как используется |
|---|---|
| Alfa Interface Sans (400, 500, 700) — шрифт Альфа-Банка из дизайн-системы Core DS | интерфейс лендинга; файлы в `landing/public/fonts/` и используются локально |

Иконки фронта нарисованы в проекте (`frontend/src/icons.js`), сторонних библиотек фронт не использует.

## Docker-образы

| Образ | Лицензия |
|---|---|
| `python:3.12-slim-bookworm` | PSF-2.0, пакеты Debian — по своим лицензиям |
| `postgres:17-bookworm` | PostgreSQL License |
| `nginx:stable-alpine` | BSD-2-Clause |
| `caddy:2.11.6-alpine` | Apache-2.0 |

## Данные и внешние сервисы

| Источник | Как используется |
|---|---|
| Данные кейса (Альфа-Банк, Changellenge): `df_Uid_data_hack.csv`, `df_Uid_payment_hack.csv` | обезличенные компании и платежи; в репозиторий не входят, загружаются локально в `data/raw/` |
| Яндекс Новости (`dzen.ru/news/search`) | поиск заголовков, анонсов и ссылок по ключевым словам; статьи открываются на сайтах изданий |
| RSS-ленты: Интерфакс, ТАСС, РБК, Коммерсантъ, Ведомости, РИА Новости, Лента.ру, Банк России, Банки.ру | запасной источник заголовков и ссылок |
| Сайты изданий | загрузка текста статей для анализа; тексты принадлежат издателям и не публикуются повторно |

Парсер не использует LLM. Рабочие сводки формирует ExpertAgent через LLM-шлюз;
детерминированный черновой агент применяется в тестах.

## LLM-шлюз организаторов

AI-компонент обращается к совместимому HTTP API, предоставленному организаторами
кейса. Адреса и идентификаторы разрешённых моделей взяты из предоставленного документа
«Новостная аналитика — Инструкция по ключам». Модель выбирается через `LLM_MODEL`;
веса моделей не поставляются и локально не запускаются. PDF аналитики банка в материалах
кейса — сканы без текстового слоя; их один раз распознаёт разрешённая модель
Qwen3-VL-30B-A3B-Instruct (`LLM_VISION_MODEL`) командой `prepare_bank_search --transcribe`. Доступ и дневной бюджет
определяются условиями организаторов. Реальная совместимость шлюза и качество
моделей требуют проверки с ключом команды; unit-тесты используют подмену LLM.

## Исследовательский пересчёт аудита

`scripts/audit/requirements.txt` отдельно закрепляет pandas (BSD-3-Clause), numpy
(BSD-3-Clause) и зависимости для локального пересчёта. Они не добавлены в runtime-образ.
Скрипты и правила аудита происходят из предоставленного командой audit_bundle;
исходные данные и сгенерированные витрины остаются локальными рабочими материалами.
