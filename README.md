> **О репозитории.** Здесь хранится демонстрационный прототип, созданный командой на хакатоне «Альфа-Будущее». Проект создан для показа работы новостной аналитики. Команда не ставила целью воспроизвести продукты Альфа-Банка. Исходные документы и датасеты из кейса в текущую версию репозитория не входят. Если у правообладателя есть вопросы к конкретному материалу, просим связаться с командой, чтобы мы могли его проверить и при необходимости убрать.

# Анализ бизнеса

**Альфа-Будущее 2026 · новостная аналитика для интернет-банка**

Модуль собирает сводку для конкретной компании и роли клиента. Пользователь видит важные события, риски и возможные действия, может открыть источники и задать вопрос по сводке.

[Открыть HTML-демо](docs/demo/index.html) — сохранённая сводка с раскрываемыми разделами и ссылками на источники. Для локального просмотра откройте файл в браузере.

## Команда

Проект команды «Весьма крутые парни» — Павел Кудинов, Евгений Марков, Матвей Леваненко-Каширский и Савелий Терещенко.

## Локальный запуск

**Стек** · Python, Django REST Framework, LangGraph, PostgreSQL, Docker Compose.

Нужны Git, Docker Engine, Docker Compose v2, ключ LLM-шлюза и файлы кейса.
Для пересчёта витрин нужны Python 3.12 и модуль `venv`; можно перенести готовые витрины.
Первый запуск из нового каталога:

```bash
git clone https://github.com/PavelFr8/alfa-future-2026-hack.git
cd alfa-future-2026-hack
```

Если репозиторий уже скачан, откройте терминал в его корне. Все команды ниже — из корня.

1. Скопируйте настройки:

   ```bash
   cp .env.example .env
   ```

2. Заполните в `.env`:
   - `DJANGO_SECRET_KEY` и `POSTGRES_PASSWORD` — собственные значения для локального запуска;
   - `LLM_API_KEY` — ключ шлюза для генерации сводок и распознавания PDF;
   - `DEMO_CLIENT_PASSWORD` — пароль демо-клиентов;
   - `JURY_PASSWORD` — пароль сотрудника `jury`;
   - `PUBLIC_URL=http://localhost:8080` — адрес модуля для ссылок из кабинета.

3. Положите CSV кейса в `data/raw/`, PDF аналитики — в `data/raw/analyzy-alfa/`.
   Файлы в Git не входят. [Подготовка данных](backend/apps/datasets/README.md#исходные-файлы),
   [распознавание и индексирование PDF](backend/agent/bank_search/README.md).
   Для полного контекста платежей и групп подготовьте или перенесите
   `data/processed/audit-v1/` по [инструкции](backend/apps/datasets/README.md#подготовка-и-запуск).
   Без витрин доступен упрощённый импорт компаний, но не полный аналитический контекст.

4. Запустите приложение и один раз подготовьте поиск по аналитике банка:

   ```bash
   docker compose up --build -d --wait
   docker compose --profile tools run --rm bank-search
   ```

   Проверьте импорт: `docker compose logs worker`. Готовность `/health/` не означает,
   что данные уже загружены. Worker импортирует данные компаний. Команда `bank-search` распознаёт недостающие
   TXT через LLM-шлюз, скачивает модели поиска и строит индекс. Готовые TXT используются повторно.

| Раздел | Локальный адрес |
|---|---|
| Клиентский модуль | http://localhost:8080/app/ |
| Вход через демо-банк | http://localhost:8080/sso/demo-bank/ |
| Кабинет сотрудника | http://127.0.0.1:8080/admin/ |
| Проверка доступности | http://localhost:8080/health/ |

Кабинет и модуль открываются на разных хостах, чтобы их сессии не заменяли друг друга.
Демо-логины: `fashion`, `pharma`, `gold`, `bakery`, `machinery`, `it`.
Пароль — значение `DEMO_CLIENT_PASSWORD` из вашего `.env`.

```bash
docker compose logs --tail=100 backend worker
docker compose stop  # выполнить, когда хотите остановить приложение
```

Swagger и OpenAPI доступны локально по адресам [Swagger UI](http://127.0.0.1:8080/api/docs/) и [OpenAPI](http://127.0.0.1:8080/api/schema/). Для входа используйте `jury` и значение `JURY_PASSWORD` из вашего `.env`.

## Документация

[Схема приложения](assets/diagrams/architecture.svg)

| Тема | Файл |
|---|---|
| Backend: модули, сервисы, очереди и импорт | [backend/ARCHITECTURE.md](backend/ARCHITECTURE.md) |
| База данных: ER-диаграммы и связи | [backend/DATABASE.md](backend/DATABASE.md) |
| Разработка, тесты и настройки | [backend/README.md](backend/README.md) |
| Сервер, HTTPS, обновление и резервные копии | [deploy/README.md](deploy/README.md) |
| Учётные записи, SSO и права API | [accounts/README.md](backend/apps/accounts/README.md) |
| Профили компаний и загрузка данных | [datasets/README.md](backend/apps/datasets/README.md) |
| Поиск новостей, кэш и worker | [news/README.md](backend/apps/news/README.md) |
| Граф агентов, проверки и лимиты | [agent/README.md](backend/agent/README.md) |
| OCR, модели и индекс банковской аналитики | [bank_search/README.md](backend/agent/bank_search/README.md) |
| Сводки, SSE, вопросы и реклама | [summaries/README.md](backend/apps/summaries/README.md) |
| Метрики и экспертные оценки | [quality/README.md](backend/apps/quality/README.md) |
| Клиентский интерфейс и лендинг | [frontend/README.md](frontend/README.md), [landing/README.md](landing/README.md) |

Сторонние компоненты и лицензии: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
