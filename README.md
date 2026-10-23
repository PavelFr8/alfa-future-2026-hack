# Новостная аналитика

Сервис новостной аналитики для кейса Альфа-Банка: клиент входит, получает сводку новостей
по своей компании и роли — с рисками, возможностями и источником для каждого вывода — и видит
по шагам, как агент её готовит. Django через ASGI, PostgreSQL, Nginx и фронт без сборки.
С ключом шлюза LLM (`LLM_API_KEY`) сводку пишет мультиагентный граф на LangGraph
(`backend/agent`), без ключа — черновой агент без ИИ. Тот же граф отдельно запускается
командой `analyze_company` и собирает полный отчёт (см. «Структура»).

## Запуск в Docker

Нужны Docker Engine и Docker Compose v2 с поддержкой
`service_completed_successfully` и `up --wait`.

```bash
cp .env.example .env
docker compose up --build -d --wait
curl --fail http://localhost:8080/health/
```

Ответ: `{"status": "ok"}`. Лендинг команды: http://localhost:8080/, модуль «Анализ бизнеса»:
http://localhost:8080/app/, админка: http://localhost:8080/admin/.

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

Nginx отдаёт лендинг команды из `landing/dist/` с корня, модуль «Анализ бизнеса» из
`frontend/` по `/app/` и статику админки из отдельного build stage backend,
а `/api/`, `/admin/` и `/health/` проксирует в Django.
`/health/` проверяет доступность ASGI-приложения, без запроса к БД и LLM.

## Боевой запуск

1. `cp .env.example .env`, затем в `.env`:
   - `DJANGO_SECRET_KEY` — длинная случайная строка, `DJANGO_DEBUG=false`;
   - `DJANGO_ALLOWED_HOSTS` и `DJANGO_CSRF_TRUSTED_ORIGINS` — адрес сервиса;
   - за HTTPS-прокси — `DJANGO_SECURE_COOKIES=true`;
   - без демо-клиентов — пустой `DEMO_CLIENT_PASSWORD` и `DEMO_ACCOUNTS_VISIBLE=false`;
   - `LLM_API_KEY` команды; если основной шлюз недоступен, в `LLM_BASE_URL` —
     запасной `https://api.alfahack-gateway26.ru/v1`.
2. Данные: CSV кейса — в `data/raw/`, витрины аудита — `python scripts/run_audit.py`
   (pandas ставится отдельно: `pip install -r scripts/audit/requirements.txt`). Worker сам
   загрузит их при старте; без витрин профили компаний будут без платёжной статистики.
3. `docker compose up --build -d --wait`.
4. Сотрудники — `manage.py createsuperuser`, клиенты — `manage.py create_client` (см. ниже).
5. Проверка: `/health/`, вход клиентом, сводка. В логе backend не должно быть строк
   «Этап графа … не удался» — если есть, там же причина (бюджет, ответ не по схеме, шлюз).

## Анализ бизнеса: вход, сводки, вопросы

С корня открывается лендинг команды (`landing/`, готовая сборка React): команда → выбор
формата → макет приложения или сайта Альфы. Кнопка «Анализ бизнеса» в макете ведёт в наш
модуль по адресу `/app/`.

1. Клиент входит. Компанию и роль сервер берёт из его учётки (`ClientAccount`): в банке эту
   связку знает его система входа. Как бы клиент ни вошёл — по паролю, cookie-сессии или
   краткоживущему токену `POST /api/v1/auth/token/` для приложения и iframe, — сводка
   готовится для его компании.
2. На главной — компания, роль и темы, которые отслеживаются, с объяснением, почему каждая выбрана.
3. «Получить сводку» запускает работу агента. Её шаги приходят стримом: профиль, темы, поиск
   новостей с живыми цифрами, отбор событий, чтение статей, затем этапы ИИ-агента: план,
   факты с цитатами, влияние на компанию, действия, проверка ревьюером, вступление — и
   проверка ссылок.
4. Сводка: главное, новостной фон в цифрах и графиках, риски и возможности, что сделать,
   ключевые события и источники.
   Каждый вывод ссылается на статьи, утверждения без источника проверка выбрасывает.
5. Справа — вопросы по сводке, ответ тоже готовится с видимыми шагами.

Демо-клиенты — шесть компаний из датасета под разными логинами с общим паролем из
`DEMO_CLIENT_PASSWORD` (задайте его в `.env` сами). Их создаёт `manage.py create_demo_clients`,
в Compose — сервис `migrate`. Попыток входа — не больше 10 в минуту с одного адреса.

| Логин | Компания | Роль |
|---|---|---|
| `fashion` | Сеть магазинов одежды (U_1595) | Финансовый директор |
| `pharma` | Фармацевтическое производство (U_257705) | Генеральный директор |
| `gold` | Золотодобывающая компания (U_137377) | Директор по закупкам |
| `bakery` | Хлебозавод (U_75026) | Главный бухгалтер |
| `machinery` | Завод горного оборудования (U_213930) | Главный инженер |
| `it` | Разработчик программного обеспечения (U_47388) | Генеральный директор |

Клиента можно завести для любой компании из данных кейса и любой роли (`ceo`, `cfo`,
`accountant`, `procurement`, `engineer`). Пароль генерируется и печатается один раз, а
повторный запуск для того же логина выдаёт новый:

```bash
docker compose exec backend python manage.py create_client ivanov --company U_47388 --role cfo --title "Разработчик ПО" --name "Иван Иванов"
```

Перед показом стоит очистить кэш, чтобы новости искались вживую, со счётчиками статей
и изданий, а не брались из кэша. Команда удаляет сводки и скачанные статьи, а клиенты и
компании остаются:

```bash
# в .env: NEWS_WARMUP_ENABLED=false — иначе worker сразу прогреет кэш заново
docker compose up -d
docker compose exec backend python manage.py reset_demo --yes
```

| Ручка | Что делает |
|---|---|
| `GET /api/v1/auth/session/` | кто вошёл; ставит cookie `csrftoken` |
| `POST /api/v1/auth/login/`, `POST /api/v1/auth/logout/` | вход и выход (нужен заголовок `X-CSRFToken`) |
| `POST /api/v1/auth/token/` | токен на час для `Authorization: Bearer` |
| `GET /api/v1/auth/demo-accounts/` | демо-клиенты для экрана входа, если `DEMO_ACCOUNTS_VISIBLE=true` |
| `GET /api/v1/me/`, `GET /api/v1/me/topics/` | профиль клиента и темы компании |
| `/api/v1/summaries/…`, `/api/v1/runs/…` | сводки, стрим шагов и вопросы — см. `backend/apps/summaries/README.md` |

Устройство фронта — в `frontend/README.md`.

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
- Основной источник — поиск Яндекс Новостей (dzen.ru/news) по российским изданиям, работает
  без VPN. На запрос Яндекс отдаёт до 200 последних заметок: по редкой теме это весь месяц,
  по частой — одна-две недели. Если Яндекс недоступен или показал капчу, парсер переключается
  на RSS-ленты Интерфакса, ТАСС, РБК, Коммерсанта, Ведомостей, РИА, Ленты, ЦБ и Банки.ру.
  Ленты дают только последние часы и дни.
- Заметки разных изданий об одном событии склеиваются в одно событие (`cluster_id`).
  Статьи не удаляются, чтобы ссылки в ответах агента не ломались.
- Поиск ждёт загрузку тем не дольше `NEWS_SEARCH_BUDGET_SECONDS`. Что не успело,
  перечислено в `pending_topics` и догрузится в фоне.
- Worker (`manage.py news_worker`) импортирует компании, в фоне прогревает кэш (около 20 тем,
  план считается по датасету), скачивает оригинальные ссылки и тексты статей из выдачи
  и раз в сутки чистит старые данные (`manage.py news_cleanup`).
- Каждый поиск пишется в журнал вызовов (`ToolCall` в админке): кто, что искал
  и какие статьи получил.
- Устройство, эксплуатация и разбор типичных проблем — в `backend/apps/news/README.md`.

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

Swagger: http://localhost:8080/api/docs/ — только для сотрудников. Без входа документация
отвечает 401, клиентам банка — 403. Чтобы пробовать ручки, сначала войдите в
http://localhost:8080/admin/ суперпользователем: Swagger ходит в API с этой сессией.
Все ручки, кроме входа, требуют авторизации.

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
| `GET /api/v1/news/status/` | состояние: какой источник работает, свежесть кэша, очередь текстов (только для администратора) |

Basic-аутентификацию API не принимает: через неё пароль можно было бы подбирать мимо
лимита на вход.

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
| `NEWS_HTTP_TIMEOUT_SECONDS` | `15` | таймаут запросов к источникам |
| `NEWS_ENRICH_TOP_N` | `10` | для скольких первых статей выдачи качать текст |
| `NEWS_SEARCH_RATE` | `60/min` | сколько поисков в минуту можно одному пользователю |
| `NEWS_TIMEZONE` | `Europe/Moscow` | по какому времени считаются дни в фильтре дат |
| `NEWS_RETENTION_DAYS` | `90` | сколько дней хранить статьи |
| `DATA_DIR` | `data` в корне репозитория | где лежит `raw/` с CSV кейса |
| `DEMO_CLIENT_PASSWORD` | пусто | общий пароль демо-клиентов; пусто — их не создаём |
| `DEMO_ACCOUNTS_VISIBLE` | `false` (в `.env.example` — `true`) | список демо-клиентов на экране входа |
| `ACCOUNTS_TOKEN_TTL_MINUTES` | `60` | сколько живёт токен из `/api/v1/auth/token/` |
| `LOGIN_RATE` | `10/min` | попыток входа в минуту с одного адреса |
| `SUMMARY_RATE` | `30/hour` | сводок в час на клиента |
| `QUESTION_RATE` | `120/hour` | вопросов в час на клиента |
| `STREAM_RATE` | `300/hour` | переподключений к стриму шагов в час на клиента |
| `DJANGO_SECURE_COOKIES` | `false` | `true` за HTTPS: cookie сессии и CSRF только по HTTPS |
| `LLM_API_KEY` | пусто | ключ шлюза LLM: с ним сводки пишет ИИ-агент, без него — черновой; остальные `LLM_*` — в `backend/agent/README.md` |

## Структура

```text
backend/
  config/          настройки, URL и ASGI
  apps/
    accounts/      клиенты: вход, токены, профиль, демо-клиенты
    companies/     компании из CSV кейса: профили, контрагенты, API
    news/          парсер новостей: темы, источники, кэш, поиск, worker, API
    summaries/     сводки: работа агента по шагам, стрим, проверка ссылок, вопросы
    analysis/      команда запуска мультиагентного анализа
    datasets/      версии, исходные профили, реестр ID, связи и проверки импорта
    payments/      наблюдения платежей и аудированные витрины
  agent/           граф агентов, LLM-клиент, prompts, schemas, tools, evals
  manage.py
frontend/          модуль «Анализ бизнеса» (/app/) без сборки: вход, главная, сводка, вопросы
landing/          лендинг команды (/): исходники React и готовая сборка dist/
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
Парсер новостей: httpx, feedparser, trafilatura; Swagger — drf-spectacular.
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

Адреса: http://127.0.0.1:8000/ — лендинг, http://127.0.0.1:8000/app/ — модуль «Анализ
бизнеса». С `DJANGO_DEBUG=true` Django сам отдаёт фронт и статику
админки. Запускайте через uvicorn, а не `runserver`: `runserver` не умеет стримить шаги
агента, и они придут пачкой в конце. Чтобы работать локально с PostgreSQL,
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
pytest --cov=apps --cov-report=term-missing --cov-fail-under=80   # так их запускает CI
node --test frontend/tests/*.test.mjs                              # тесты фронта, Node 20+
```

Тесты запускаются из корня репозитория и не требуют `.env` и PostgreSQL:
`pytest-django` берёт настройки `config.settings_test` (SQLite и тестовый секрет).
Тесты приложений кладите в `backend/apps/<app>/tests/`, общие — в `backend/tests/`.

`.gitattributes` держит LF во всех текстовых файлах, в том числе на Windows
с `core.autocrlf=true`: с CRLF `entrypoint.sh` не запускается в контейнере.

В CI четыре job: `tests` запускает pytest на SQLite, `data-postgres` — весь набор тестов
на PostgreSQL, `frontend` — тесты фронта, `smoke` — ruff, сборку и запуск Compose, проверку
`/health/`, фронта, входа в админку и того, что Swagger закрыт.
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
