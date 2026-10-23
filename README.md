# Новостная аналитика

Каркас системы анализа новостей для кейса Альфа-Банка. Сейчас запускаются Django
через ASGI, PostgreSQL и Nginx. Есть `/health/`, стандартная админка Django,
профили компаний и парсер новостей с API (см. «Парсер новостей»).
Есть первый срез мультиагентного анализа через команду `analyze_company`.
Frontend пока нет.

## Запуск в Docker

Нужны Docker Engine и Docker Compose v2 с поддержкой
`service_completed_successfully` и `up --wait`.

```bash
cp .env.example .env
docker compose up --build -d --wait
curl --fail http://localhost:8080/health/
```

Ответ: `{"status": "ok"}`. Админка: http://localhost:8080/admin/.
Корневой маршрут `/` пока возвращает 404 — интерфейса ещё нет.

```bash
docker compose exec backend python manage.py createsuperuser
docker compose logs -f backend
docker compose down
```

PostgreSQL хранится в именованном volume и сохраняется после `down`.
При изменении пароля в `.env` пароль существующего пользователя БД сам не меняется.
Порт HTTP доступен только на localhost; БД наружу не публикуется.

Сервисы запускаются по цепочке: здоровая БД → одноразовый `migrate` → backend → Nginx.
Код backend работает от непривилегированного пользователя. Миграции применяет только
`migrate`, без фикстур и создания пользователей. После добавления новых миграций:

```bash
docker compose build
docker compose run --rm migrate
docker compose up -d --wait
```

Nginx получает статику из отдельного build stage того же backend.
`/health/` проверяет доступность ASGI-приложения, без запроса к БД и LLM.

## Парсер новостей

Парсер собирает новости по темам, важным для конкретной компании, и хранит их в PostgreSQL.

### Данные кейса

CSV в git не хранятся. Положите в `data/raw/` файлы `df_Uid_data_hack.csv` и
`df_Uid_payment_hack.csv` из папки «Данные для участников»:

```bash
uvx gdown --folder https://drive.google.com/drive/folders/1Ep8wWoEHTg5Q8kwrLx2j_xFyxGUEVxFq -O /tmp/case-data
cp /tmp/case-data/*/df_Uid_*.csv data/raw/
```

При наличии только исходных CSV worker загрузит базовые профили
(`manage.py import_companies --if-empty`). Для групповых статусов и полного контекста
нужны также `df_Fid_Uid_link_hack.csv` и витрины аудита — см. следующий раздел.
Без файлов всё работает, но компаний в базе нет. В выгрузке один id (`U_428697`)
записан у 12 разных компаний — такие id импорт пропускает и пишет об этом в лог.

### Аудированный контекст компаний

Отчёт, notebook и расположение материалов — в [docs/audit/](docs/audit/README.md).

Добавлен версионируемый импорт исходников и витрин аудита: группы, все
наблюдения платёжной выгрузки, качество данных и отраслевые зависимости. Подготовка файлов,
миграции и команды запуска — в [инструкции слоя данных](backend/apps/datasets/README.md).
`GET /api/v1/companies/{id}/context/` возвращает контекст с происхождением значений.
При активном срезе `large_only=true` выбирает участников подтверждённых крупных групп.
Роли контрагентов в API теперь `payee/payer`, отдельно от предположений об их бизнес-роли.

### Как это работает

- Компания раскладывается на темы: своя отрасль по ОКВЭД, макро (ставка, курс, инфляция
  и т. д.), страны внешней торговли, регион, отрасли крупнейших контрагентов по платежам.
  У каждой темы есть `matched_by` — признаки из CSV, по которым она выбрана.
- Тема — ключ кэша. Свежая тема (моложе `NEWS_TOPIC_TTL_MINUTES`) отдаётся из базы,
  устаревшая догружается прямо во время запроса. Крона нет.
- Основной источник — поиск Google News по словам и датам за последние 30 дней.
  Из России без VPN он заблокирован, поэтому при недоступности парсер переключается
  на RSS-ленты Интерфакса, ТАСС, РБК, Коммерсанта, Ведомостей, РИА, Ленты, ЦБ и Банки.ру.
  Ленты дают только последние часы и дни.
- Заметки разных изданий об одном событии склеиваются в одно событие (`cluster_id`).
  Статьи не удаляются, чтобы ссылки в ответах агента не ломались.
- Поиск ждёт загрузку тем не дольше `NEWS_SEARCH_BUDGET_SECONDS`. Что не успело,
  перечислено в `pending_topics` и догрузится в фоне.
- Worker (`manage.py news_worker`) импортирует компании, прогревает кэш (около 20 тем,
  план считается по датасету) и скачивает оригинальные ссылки и тексты статей из выдачи.
- Каждый поиск пишется в журнал вызовов (`ToolCall` в админке): кто, что искал
  и какие статьи получил.

### Проверка групповых статусов

Worker автоматически импортирует подготовленные витрины из `data/processed/audit-v1/`.
Если доступны только исходные CSV, групповые статусы остаются неизвестными.
Для уже запущенного проекта импорт можно выполнить вручную:

```bash
docker compose exec -T worker python manage.py import_audited_dataset --raw-dir /data/raw --features-dir /data/processed/audit-v1
```

Примеры для CSV из текущего аудита. В `--user admin` укажите своё имя пользователя;
`curl` запросит пароль интерактивно. Нужен `jq` для компактного вывода.

```bash
# Участник подтверждённой крупной группы: true / confirmed_large.
curl --fail --silent --show-error --user admin http://localhost:8080/api/v1/companies/U_67/ | jq '{id, is_large_group, group_status}'

# Группа ниже порога по предоставленным участникам: false / below_threshold_on_provided_members.
curl --fail --silent --show-error --user admin http://localhost:8080/api/v1/companies/U_76/ | jq '{id, is_large_group, group_status}'

# Данных действительно недостаточно: null / unknown_missing_data.
curl --fail --silent --show-error --user admin http://localhost:8080/api/v1/companies/U_195/ | jq '{id, is_large_group, group_status}'

# Только участники подтверждённых крупных групп — count должен быть 34689.
curl --fail --silent --show-error --user admin 'http://localhost:8080/api/v1/companies/?large_only=true&limit=3' | jq '{count, examples: [.results[] | {id, is_large_group, group_status}]}'

# Подробное обоснование: версия данных, группа и показатели полноты.
curl --fail --silent --show-error --user admin http://localhost:8080/api/v1/companies/U_76/context/ | jq '{id, group_status, provenance, group_stats}'
```

Эти ID и количество относятся к текущей выгрузке. На другом наборе данных ожидаемые
значения могут измениться. Контракт трёх статусов также проверяется в
`backend/apps/datasets/tests/test_import.py` на синтетическом наборе.

### Как потыкать

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec backend python manage.py createsuperuser
```

Swagger: http://localhost:8080/api/docs/ → Authorize → `basicAuth` с логином и паролем
суперпользователя. Все ручки, кроме документации, требуют входа.

| Ручка | Что делает |
|---|---|
| `GET /api/v1/companies/?large_only=true&q=…` | компании, крупные сверху |
| `GET /api/v1/companies/{id}/` | профиль, продукты банка, крупнейшие контрагенты |
| `GET /api/v1/companies/{id}/context/` | аудированный контекст, причины пропусков и доказательства |
| `GET /api/v1/news/companies/{id}/topics/` | темы компании и почему они выбраны |
| `POST /api/v1/news/search/` | новости по `company_id`, `topics` или `keywords`, с датами |
| `GET /api/v1/news/articles/{id}/` | статья: оригинальная ссылка и текст |
| `GET /api/v1/news/topics/` | что лежит в кэше и насколько оно свежее |
| `POST /api/v1/news/warmup/` | прогреть кэш (только для администратора) |

```bash
curl -u admin:пароль -H "Content-Type: application/json" -H "X-Caller: agent" \
  -d '{"company_id": "U_1465", "limit": 10}' http://localhost:8080/api/v1/news/search/
```

Первый запрос по компании загружает её темы, повторный в течение часа отвечает из кэша
(`topics[].from_cache: true`). Агент живёт в том же проекте и может звать парсер без HTTP:

```python
from apps.news.application.search import SearchQuery
from apps.news.container import get_parser

result = get_parser().search.search(SearchQuery(company_id="U_1465", caller="agent"))
```

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `NEWS_WARMUP_ENABLED` | `false` (в `.env.example` — `true`) | прогрев кэша при старте worker |
| `NEWS_TOPIC_TTL_MINUTES` | `60` | сколько минут тема считается свежей |
| `NEWS_WINDOW_DAYS` | `30` | за какой период ищем новости |
| `NEWS_SEARCH_BUDGET_SECONDS` | `8` | сколько поиск ждёт загрузку тем |
| `NEWS_SOURCE_WINDOW_DAYS` | `10` | на окна какой длины режем период для Google News |
| `NEWS_HTTP_TIMEOUT_SECONDS` | `15` | таймаут запросов к источникам |
| `NEWS_ENRICH_TOP_N` | `10` | для скольких первых статей выдачи качать текст |
| `DATA_DIR` | `data` в корне репозитория | где лежит `raw/` с CSV кейса |

## Структура

```text
backend/
  config/          настройки, URL и ASGI
  apps/
    companies/     компании из CSV кейса: профили, контрагенты, API
    news/          парсер новостей: темы, источники, кэш, поиск, worker, API
    analysis/      команда запуска мультиагентного анализа
    datasets/      версии, исходные профили, реестр ID, связи и проверки импорта
    payments/      наблюдения платежей и аудированные витрины
  agent/           граф агентов, LLM-клиент, prompts, schemas, tools, evals
  manage.py
data/
  raw/             локальные исходные CSV и документы
  processed/       обработанные данные
artifacts/         локальные результаты экспериментов и модели
nginx/             HTTP proxy и статика
requirements.txt  зафиксированные runtime-зависимости
```

AI-компонент — Python-пакет в том же проекте. Команда
`python manage.py analyze_company <company_id>` создаёт JSON-отчёт: план поиска,
факты с цитатами, влияние на компанию и проверенные рекомендации. Оркестрация использует LangChain и LangGraph. Конфигурация LLM,
порядок запуска и ограничения описаны в [backend/agent/README.md](backend/agent/README.md).
Аналитические материалы банка пока не подключены; отчёт явно отмечает это ограничение.
Когда появится обработка заданий,
worker можно запускать из backend-образа. Redis, векторная БД и MLflow
пока не подключены. Соглашения для ML-разработчика — в `backend/agent/README.md`.

## Окружение и зависимости

Python 3.12, Django 6.1.2, DRF 3.18.3, Uvicorn 0.54.0, Psycopg 3.3.6.
Парсер новостей: httpx, feedparser, googlenewsdecoder, trafilatura; Swagger — drf-spectacular.
Образы: Python 3.12 slim, PostgreSQL 17, Nginx stable. Docker-теги позволяют получать
исправления внутри выбранных веток; для идентичной production-сборки закрепите digest.
Runtime-зависимости, включая транзитивные, закреплены в `requirements.txt`.
При обновлении синхронизируйте его с `pyproject.toml`, например так:

```bash
uv pip compile pyproject.toml --python-version 3.12 --python-platform x86_64-unknown-linux-gnu \
  -c requirements.txt --no-header --no-annotate
```

Сторонние компоненты, источники данных и их лицензии перечислены в `THIRD_PARTY_NOTICES.md`.

| Переменная | Назначение |
|---|---|
| `DJANGO_SECRET_KEY` | Обязательный секрет Django |
| `DJANGO_DEBUG` | `true` только для разработки; по умолчанию `false` |
| `DJANGO_ALLOWED_HOSTS` | Разрешённые хосты через запятую |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Доверенные origins со схемой и портом |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Доступ к БД |
| `POSTGRES_HOST`, `POSTGRES_PORT` | В Compose: `db`, `5432` |
| `HTTP_PORT` | Локальный порт Nginx, по умолчанию `8080` |
| `WEB_CONCURRENCY` | Число процессов Uvicorn, по умолчанию `1` |
| `DATABASE_ENGINE` | `sqlite` только для локальной проверки без PostgreSQL |
| `SQLITE_PATH` | Путь к локальной SQLite при явном выборе этого режима |

`.env` исключён из Git и Docker build context. Пример настроен на локальную разработку.
Перед внешним развёртыванием замените секреты, отключите DEBUG, задайте хосты,
настройте HTTPS и secure cookies. Текущий proxy рассчитан на локальный HTTP.

## Локально без Docker

Нужен Python 3.12+ с модулем venv. На Linux/macOS:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
set -a
. ./.env
set +a
# Только для локального запуска без PostgreSQL:
export DATABASE_ENGINE=sqlite
cd backend
python manage.py migrate
python manage.py createsuperuser
uvicorn config.asgi:application --reload --host 127.0.0.1 --port 8000
```

Адрес: http://127.0.0.1:8000/health/. Uvicorn напрямую не отдаёт статику админки;
для полноценной админки используйте Compose. Чтобы работать локально с PostgreSQL,
уберите `DATABASE_ENGINE=sqlite` и укажите доступный `POSTGRES_HOST` в окружении.
Django сам файл `.env` не загружает — это делает Compose или shell перед запуском.

Проверки из корня репозитория с загруженным окружением:

```bash
python backend/manage.py check
ruff check backend
ruff format --check backend
docker compose config --quiet
```

## Тесты

```bash
python -m pip install -r requirements-dev.txt
pytest
```

Тесты запускаются из корня репозитория и не требуют `.env` и PostgreSQL:
`pytest-django` берёт настройки `config.settings_test` (SQLite и тестовый секрет).
Тесты приложений кладите в `backend/apps/<app>/tests/`, общие — в `backend/tests/`.

`.gitattributes` держит LF во всех текстовых файлах, в том числе на Windows
с `core.autocrlf=true`: с CRLF `entrypoint.sh` не запускается в контейнере.

В CI `tests` запускает pytest на SQLite, `data-postgres` запускает весь набор тестов на PostgreSQL, `smoke` — ruff, сборку и запуск Compose, проверку
`/health/` и входа в админку.
Запуск Compose проверен: образы собираются, миграции PostgreSQL завершаются успешно,
backend проходит healthcheck; через Nginx доступны `/health/`, вход в админку и её статика.

### Проверка платёжного контекста

```bash
curl --fail --silent --show-error --user admin http://localhost:8080/api/v1/companies/U_76/context/ | jq '{id, payment_activity_status, payment_stats, counterparties, unavailable_fields}'
curl --fail --silent --show-error --user admin http://localhost:8080/api/v1/companies/U_67/context/ | jq '{id, payment_activity_status, payment_stats, unavailable_fields}'
```

В исходном срезе `U_76` имеет входящий объём 16 437 000 RUB, исходящий
42 322 000 RUB и 96/32 контрагента соответственно. API показывает до трёх
крупнейших контрагентов каждого направления, суммируя все строки пары и исключая
самопереводы. Непрофилированные контрагенты сохраняются с пустым ОКВЭД.
У `U_67` платежей в выборке нет (`payment_activity_status=no_observed_payments`):
объёмы равны нулю, доли и концентрация — `null`, поскольку знаменатель равен нулю.
Это не означает отсутствия платежей компании за пределами предоставленной выборки.

`unavailable_fields` объясняет пустые значения: `no_observed_payment_volume` —
нет объёма для расчёта доли; `concentration_unusable` — концентрация непригодна
из-за качества данных; `source_not_provided` — значение отсутствует в источнике.
Дата актуальности профиля и конец платёжного периода не предоставлены.
Необязательные пустые метаданные в `company_evidence` опускаются; фактические
неизвестные значения сохраняются как `null`. Числа из аудированных CSV в
`payment_stats` и `group_stats` сохраняются строками без потери точности.

## Проверка перед отправкой изменений

```bash
python -m pip install -r requirements-dev.txt
ruff check backend scripts
ruff format --check backend scripts
pytest -q
docker compose config --quiet
docker compose build
docker compose run --rm migrate
docker compose up -d --wait
docker compose exec -T backend python manage.py check
docker compose exec -T backend python manage.py makemigrations --check --dry-run
# После загрузки аудированного среза:
docker compose exec -T backend python manage.py verify_audited_dataset
docker compose exec -T backend python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml
curl --fail http://localhost:8080/health/
git diff --check
git status --short
```

CI запускает весь набор тестов на SQLite и PostgreSQL 17, проверяет форматирование,
миграции, OpenAPI и старт Compose. Тесты LLM используют подменённый шлюз: доступность
внешней модели и качество её ответов требуют отдельного запуска `analyze_company`
с командным ключом, как описано в [инструкции агента](backend/agent/README.md).
Пустая установка без CSV запускается, но список компаний будет пустым.

Nginx обновляет адрес backend через Docker DNS, поэтому пересоздание backend
не требует ручного reload proxy; обновление DNS может занять до 10 секунд.
`.env`, исходные CSV, витрины и локальные отчёты исключены из Git.
Исходные PDF/DOCX организаторов хранятся локально в `artifacts/case/`.
Проверяйте новые файлы через `git status`: новые приложения, миграции, prompts и
тесты должны попасть в коммит вместе с изменённым кодом.

## Готовый отчёт для руководителя

```bash
python3 scripts/analyze_company.py U_76 --limit 3
```

Команда создаёт на компьютере папку `artifacts/reports/U_76_<run_id>/`.
Откройте **`final_report.html`**: это оформленный отчёт с оглавлением, резюме,
таблицами показателей, интерпретацией новостей, действиями, фактчеком и источниками.
Рядом сохраняются Markdown, полный JSON, проверки фактов, источники, расход токенов,
журнал этапов, manifest с хешами и ZIP всего комплекта.

Финальный текст пишет отдельный агент; другой агент проверяет его обоснованность.
Публикация существующего анализа не требует заново собирать новости или оплачивать
полный цикл — см. [инструкцию публикации](backend/agent/README.md#оформить-существующий-анализ-без-повторного-исследования).
