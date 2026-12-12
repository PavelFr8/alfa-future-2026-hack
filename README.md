> **О репозитории.** Здесь хранится демонстрационный прототип, созданный командой на хакатоне «Альфа-Будущее». Проект создан для показа работы новостной аналитики. Команда не ставила целью воспроизвести продукты Альфа-Банка. Исходные документы и датасеты из кейса в текущую версию репозитория не входят. Если у правообладателя есть вопросы к конкретному материалу, просим связаться с командой, чтобы мы могли его проверить и при необходимости убрать.

# Новостная аналитика для принятия бизнес-решений

> **Финальная версия для тестирования:** тестировать нужно именно коммит `2a1861c` (`upd: Обновил документацию`) в ветке `main`.

> **Важно для жюри:** команда разместила решение на [собственном стенде](https://alfa-hack.suchacoolguys.ru/). Перед проверкой просим активировать выданный команде API-ключ для LLM, чтобы работала генерация сводок и ответов. По любым вопросам или проблемам пишите в Telegram: [@PvlKud](https://t.me/PvlKud).

Модуль «Новостная аналитика для принятия бизнес-решений» для интернет-банка, разработанный на хакатоне **Альфа-Будущее 2026**.
Формирует сводку по компании и роли клиента: события, риски, возможности и действия
со ссылками на новости и аналитику Альфа-Банка. Показывает ход анализа, отвечает
на вопросы по сводке и собирает оценки клиентов и экспертов.

Стек: Python, Django REST Framework, LangGraph, PostgreSQL, Nginx и Docker Compose.
Клиентский модуль — JavaScript без сборки; лендинг — React.

## Как работает система

![Архитектура приложения](assets/diagrams/architecture.svg)

[Открыть схему крупнее](assets/diagrams/architecture.svg). Подробные схемы — в документации
[агента](backend/agent/README.md#схема-работы), [поиска по PDF](backend/agent/bank_search/README.md#схема-работы)
и [жизненного цикла сводки](backend/apps/summaries/README.md#схема-работы).

[Карта внутренних сервисов backend](backend/ARCHITECTURE.md) · [ER-диаграммы базы данных](backend/DATABASE.md).

## Команда

- Кудинов Павел Дмитриевич — [PavelFr8](https://github.com/PavelFr8)
- Марков Евгений — [Divan1961](https://github.com/Divan1961)
- Леваненко-Каширский Матвей — [n0n3o](https://github.com/n0n3o)
- Терещенко Савелий — [tyret01](https://github.com/tyret01)

## Демонстрация

Начните с [маршрута проверки для жюри](https://bank-alfa-hack.suchacoolguys.ru/admin/case/).
[Компании, роли и сценарий показа](deploy/DEMO.md).

| Раздел | Адрес |
|---|---|
| Лендинг | https://alfa-hack.suchacoolguys.ru/ |
| Swagger | https://bank-alfa-hack.suchacoolguys.ru/api/docs/ |
| Вход клиентом без пароля | https://alfa-hack.suchacoolguys.ru/sso/demo-bank/ |
| Кабинет сотрудника и проверка по кейсу | https://bank-alfa-hack.suchacoolguys.ru/admin/case/ |

Тестовые доступы на стенде:

| Куда входить | Логин | Пароль |
|---|---|---|
| Кабинет сотрудника, Swagger и скачивание OpenAPI-схемы | `jury` | `<пароль от команды>` |
| [Клиентский модуль](https://alfa-hack.suchacoolguys.ru/app/) | `fashion`, `pharma`, `gold`, `bakery`, `machinery` или `it` | `<пароль от команды>` |

## Локальный запуск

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

## Swagger и API

| | Swagger UI | OpenAPI-схема |
|---|---|---|
| Стенд | [Открыть Swagger](https://bank-alfa-hack.suchacoolguys.ru/api/docs/) | [Скачать схему](https://bank-alfa-hack.suchacoolguys.ru/api/schema/) |
| Локально | http://127.0.0.1:8080/api/docs/ | http://127.0.0.1:8080/api/schema/ |

**На стенде для Swagger и скачивания схемы: логин `jury`, пароль `<пароль от команды>`.**
Введите их в диалоге браузера или предварительно войдите в кабинет сотрудника
на том же хосте. У схемы нет отдельного пароля.

Локально используйте `jury` и пароль из `JURY_PASSWORD` вашего `.env`.
Доступ требует `is_staff`; клиентские учётки для Swagger не подходят.

## Документация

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
