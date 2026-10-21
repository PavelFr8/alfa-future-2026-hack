# Новостная аналитика

Каркас системы анализа новостей для кейса Альфа-Банка. Сейчас запускаются Django
через ASGI, PostgreSQL и Nginx. Есть `/health/` и стандартная админка Django.
Моделей предметной области, парсеров, API аналитики, frontend и логики агента пока нет.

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

## Структура

```text
backend/
  config/          настройки, URL и ASGI
  apps/            место для будущих Django-приложений
  agent/           будущий AI-компонент: prompts, schemas, tools, evals
  manage.py
data/
  raw/             локальные исходные CSV и документы
  processed/       обработанные данные
artifacts/         локальные результаты экспериментов и модели
nginx/             HTTP proxy и статика
requirements.txt  зафиксированные runtime-зависимости
```

AI-компонент — Python-пакет в том же проекте. Когда появится обработка заданий,
worker можно запускать из backend-образа. Redis, векторная БД и MLflow
пока не подключены. Соглашения для ML-разработчика — в `backend/agent/README.md`.

## Окружение и зависимости

Python 3.12, Django 6.1.2, DRF 3.18.3, Uvicorn 0.54.0, Psycopg 3.3.6.
Образы: Python 3.12 slim, PostgreSQL 17, Nginx stable. Docker-теги позволяют получать
исправления внутри выбранных веток; для идентичной production-сборки закрепите digest.
Runtime-зависимости, включая транзитивные, закреплены в `requirements.txt`.
При обновлении синхронизируйте его с `pyproject.toml`.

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

В CI два job: `tests` запускает pytest, `smoke` — ruff, сборку и запуск Compose, проверку
`/health/` и входа в админку.
Запуск Compose проверен: образы собираются, миграции PostgreSQL завершаются успешно,
backend проходит healthcheck; через Nginx доступны `/health/`, вход в админку и её статика.
