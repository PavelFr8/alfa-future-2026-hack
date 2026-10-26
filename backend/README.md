# Разработка

Команды выполняются из корня репозитория. Для запуска в Docker см.
[README проекта](../README.md#локальный-запуск), для сервера — [deploy/README.md](../deploy/README.md).

## Схемы

- [Карта backend и внутренние сервисы](ARCHITECTURE.md): запросы, сводки, ответы, парсер, worker и импорт.
- [ER-диаграммы базы данных](DATABASE.md): таблицы, поля, ключи, кратности и правила удаления.

## Python без Docker

Нужны Python 3.12+, модуль `venv` и Node.js 22+ для тестов клиентского модуля.
Для лендинга нужен Node.js 24.15+. Все команды — из корня репозитория, Bash.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Если `.env` ещё нет, скопируйте `.env.example`. Заполните ключ LLM и пароли
по [инструкции запуска](../README.md#локальный-запуск). Для загрузки через Bash значения
со спецсимволами заключайте в одинарные кавычки. Затем в этом терминале:

```bash
set -a
. ./.env
set +a
export DATABASE_ENGINE=sqlite DJANGO_DEBUG=true
export PUBLIC_URL=http://localhost:8000
export DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
python backend/manage.py migrate
python backend/manage.py create_demo_clients
python backend/manage.py create_jury
```

Разместите CSV и готовые витрины по [инструкции данных](apps/datasets/README.md).
Подготовьте [индекс PDF](agent/bank_search/README.md#подготовка) Python-командой из той инструкции.
Для страницы лендинга соберите [landing/dist](../landing/README.md#сборка).

Запустите backend, оставаясь в корне:

```bash
uvicorn --app-dir backend config.asgi:application --reload --host 127.0.0.1 --port 8000
```

Во втором терминале перейдите в корень того же репозитория и запустите worker:

```bash
. .venv/bin/activate
set -a
. ./.env
set +a
export DATABASE_ENGINE=sqlite DJANGO_DEBUG=true
export PUBLIC_URL=http://localhost:8000
export DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:8000,http://127.0.0.1:8000
python backend/manage.py news_worker
```

Модуль: `http://localhost:8000/app/`. Кабинет: `http://127.0.0.1:8000/admin/`.
Разные хосты разделяют сессии клиента и сотрудника. Swagger — `/api/docs/` на хосте
кабинета. Django отдаёт фронт и статику админки при DEBUG; для SSE нужен ASGI.
SQLite подходит для разработки; Compose использует PostgreSQL для параллельной работы.
Остановка обоих процессов — `Ctrl+C` в их терминалах.

## Настройки

Исходные значения и комментарии — в [.env.example](../.env.example).

| Группа | Переменные | Подробности |
|---|---|---|
| Django и БД | `DJANGO_*`, `POSTGRES_*`, `HTTP_PORT`, `DB_POOL_SIZE` | [Развёртывание](../deploy/README.md) |
| Вход | `DEMO_CLIENT_PASSWORD`, `JURY_PASSWORD`, `BANK_SSO_SECRET`, `BANK_DEMO_ENABLED`, `PUBLIC_URL` | [Учётные записи](apps/accounts/README.md) |
| Анализ | `LLM_*`, `SUMMARY_EVENTS_FOR_AGENT`, `SUMMARY_CONCURRENCY` | [Агент](agent/README.md) |
| Новости | `NEWS_*` | [Парсер](apps/news/README.md) |
| OCR и поиск по PDF | `LLM_VISION_MODEL`, `BANK_MATERIALS_DIR`, `BANK_SEARCH_DIR`, `BANK_SEARCH_MIN_SCORE` | [Аналитика банка](agent/bank_search/README.md) |

`.env` не попадает в Git и Docker-образ. Compose передаёт его сервисам; при запуске
Python напрямую переменные нужно загрузить в окружение, как показано выше.

## Проверки

В активированном окружении с `requirements-dev.txt`, из корня проекта.
Эти команды не требуют LLM-ключа; для Django-проверок используется тестовая конфигурация.

```bash
ruff check backend scripts
ruff format --check backend scripts
pytest --cov=apps --cov=agent --cov-report=term-missing --cov-fail-under=80
node --test frontend/tests/*.test.mjs
DATABASE_ENGINE=sqlite DJANGO_SETTINGS_MODULE=config.settings_test python backend/manage.py check
DATABASE_ENGINE=sqlite DJANGO_SETTINGS_MODULE=config.settings_test python backend/manage.py makemigrations --check --dry-run
DATABASE_ENGINE=sqlite DJANGO_SETTINGS_MODULE=config.settings_test python backend/manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml
```

Pytest использует `config.settings_test`: `.env` и внешний LLM не требуются.
Проверки лендинга — в [его README](../landing/README.md#сборка).
[CI](../.github/workflows/check.yml) также запускает тесты на PostgreSQL 17 и проверяет Docker-сборку.

## Каталоги

- `config/` — настройки, маршруты, ASGI.
- `apps/` — пользователи, данные, новости, сводки, мониторинг и команды управления.
- `agent/` — LangGraph, LLM-клиенты, промпты, проверки источников и банковский поиск.
- `../frontend/`, `../landing/` — клиентский модуль и лендинг.
- `../scripts/` — подготовка данных и оценка результатов анализа.
