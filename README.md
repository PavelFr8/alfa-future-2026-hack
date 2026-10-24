# Новостная аналитика

Модуль «Анализ бизнеса» для кейса Альфа-Банка. Клиент входит и получает сводку новостей
по своей компании и роли:
- риски и возможности для компании;
- что сделать;
- ключевые события;
- новостной фон в цифрах и графиках.

Каждый вывод ссылается на настоящие статьи. Пока сводка готовится, клиент по шагам видит,
как ИИ-агент ищет новости, выделяет факты, оценивает влияние и проверяет себя. Потом можно
задать уточняющий вопрос.

Внутри:
- **Парсер новостей:** Яндекс Новости и RSS-ленты, кэш тем в PostgreSQL.
- **Мультиагентный граф на LangGraph** (`backend/agent`): планировщик, исследователь,
  эксперт по каждой новости, независимый ревьюер и отдельный стратег.
  Проверенные карточки собираются кодом, без финального переписывания.
- **Фронт без сборки** (`frontend/`) и **лендинг команды на React** (`landing/`).
- **Django через ASGI, PostgreSQL, Nginx, Docker Compose.**

## Быстрый старт

Нужны Docker Engine и Docker Compose v2.

```bash
cp .env.example .env
# в .env: DEMO_CLIENT_PASSWORD=<пароль демо-клиентов>, LLM_API_KEY=<ключ команды>
docker compose up --build -d --wait
```

| Адрес | Что там |
|---|---|
| http://localhost:8080/ | лендинг команды; кнопка «Анализ бизнеса» ведёт в модуль |
| http://localhost:8080/app/ | модуль «Анализ бизнеса»: вход демо-клиентом, сводка, вопросы |
| http://localhost:8080/admin/ | админка (`docker compose exec backend python manage.py createsuperuser`) |
| http://localhost:8080/health/ | `{"status": "ok"}` |

Для экспертных сводок нужен `LLM_API_KEY`: без ключа сервис сообщает об ошибке конфигурации. Без CSV кейса в `data/raw/` компаний в базе нет (см.
«Данные кейса»).

```bash
docker compose logs -f backend worker   # логи
docker compose down                      # остановить; база сохраняется в volume
```

## Как устроено

```text
Клиент ── вход (ClientAccount: компания и роль) ──► «Получить сводку»
   │
   ▼  шаги приходят стримом (SSE), их видно на экране
профиль → темы компании → поиск новостей → отбор событий → чтение статей
   │                                                  (с распределением между темами)
   ▼
ИИ-агент (LangGraph): факты → персональная карточка новости → ревьюер
                      → стратег по проверенным карточкам → ревьюер → сборка кодом
   │
   ▼
проверка ссылок: вывод без настоящей статьи не попадает в сводку
```

- **Темы.** Компания раскладывается на темы по данным кейса: своя отрасль, ставка
  и кредиты, курс, страны внешней торговли, регион, отрасли контрагентов по платежам.
  У каждой темы есть причина выбора — её видно на главной.
- **Новости граф не ищет сам.** Он получает события, которые клиент только что видел
  в поиске, с распределением по темам. Поэтому каждая ссылка сводки ведёт на найденную статью.
- **Повторяемость.** Основная тема события не зависит от компании. Кэш основного LLM-клиента
  учитывает полный запрос, модель, настройки и шлюз; ревью и стратегия проверяются отдельно.
- **Только новости темы.** В тему попадает заметка, в заголовке которой есть слово темы:
  «хлеб» для хлебопечения, «литов» для Литвы. Отрасль берётся по самому точному коду ОКВЭД:
  хлебозавод получает «Хлебопечение», а не всю пищевую промышленность.
- **Сбой ИИ.** Сохраняются только проверенные выводы; при незавершённых этапах
  отчёт честно помечается частичным. Обычные ограничения источников не означают сбой.
- **Уточняющие вопросы.** Отдельный агент использует профиль компании, факты и материалы
  банка из сохранённого анализа. Ответ проходит числовые проверки и независимое ревью.

Подробнее:
- контракт агента, события стрима, формат сводки и клиентские ручки — `backend/apps/summaries/README.md`;
- граф агентов и настройки шлюза — `backend/agent/README.md`;
- парсер — `backend/apps/news/README.md`;
- данные кейса — `backend/apps/datasets/README.md`;
- фронт — `frontend/README.md`, лендинг — `landing/README.md`.

## Показ

Демо-клиенты — шесть компаний из датасета с общим паролем из `DEMO_CLIENT_PASSWORD`.
Их создаёт сервис `migrate` (`manage.py create_demo_clients`).

| Логин | Компания | Роль |
|---|---|---|
| `it` | Разработчик программного обеспечения (U_47388) | Генеральный директор |
| `fashion` | Сеть магазинов одежды (U_1595) | Финансовый директор |
| `pharma` | Фармацевтическое производство (U_257705) | Генеральный директор |
| `gold` | Золотодобывающая компания (U_137377) | Директор по закупкам |
| `bakery` | Хлебозавод (U_75026) | Главный бухгалтер |
| `machinery` | Завод горного оборудования (U_213930) | Главный инженер |

Чтобы на показе новости искались вживую, со счётчиками статей и изданий, а не брались
из кэша, перед показом сбросьте сводки и скачанные статьи. Клиенты и компании останутся.

```bash
# в .env: NEWS_WARMUP_ENABLED=false — иначе worker сразу прогреет кэш заново
docker compose up -d
docker compose exec backend python manage.py reset_demo --yes
```

Клиента можно завести для любой компании из данных и любой роли (`ceo`, `cfo`,
`accountant`, `procurement`, `engineer`). Пароль генерируется и печатается один раз:

```bash
docker compose exec backend python manage.py create_client ivanov --company U_47388 --role cfo --title "Разработчик ПО" --name "Иван Иванов"
```

## ИИ-агент

Рабочий адаптер — `ExpertAgent`, режим `LLM_PIPELINE=expert`. Каждая новость получает
персональное мнение с доказательствами; отдельный стратег формирует общие возможности.
Ревьюер возвращает замечания к конкретным полям. Одобренный текст не переписывается.

Аналитика Альфа-Банка и применение её к компании выделены отдельно; вывод ИИ не выдаётся
за мнение банка. PDF доступны авторизованному клиенту с проверкой целостности файла.

Модель и настройки — в `.env.example`. `LLM_MAX_TOTAL_TOKENS=0` отключает суммарный
токенный бюджет; ограничения одного ответа и числа вызовов сохраняются. Отбор событий
задаёт `SUMMARY_EVENTS_FOR_AGENT` (1–20). Детали: [архитектура агента](backend/agent/README.md),
[объединение веток](docs/final-union.md).

```bash
python3 scripts/analyze_company.py U_76 --limit 3
```

## Данные кейса

CSV в git не хранятся. Положите в `data/raw/` файлы `df_Uid_data_hack.csv`,
`df_Uid_payment_hack.csv` и `df_Fid_Uid_link_hack.csv` из папки «Данные для участников»:

```bash
uvx gdown --folder https://drive.google.com/drive/folders/1Ep8wWoEHTg5Q8kwrLx2j_xFyxGUEVxFq -O /tmp/case-data
cp /tmp/case-data/*/df_*.csv data/raw/
```

Из CSV строятся витрины аудита: группы компаний, платёжная статистика, отраслевые доли.
С ними агент знает о компании заметно больше.

```bash
pip install -r scripts/audit/requirements.txt   # pandas — только для пересчёта
python scripts/run_audit.py                     # data/processed/audit-v1, около 30 с
```

Worker при старте сам загрузит витрины в базу и обновит статистику планировщика БД. Без
витрин он загружает базовые профили из CSV (`import_companies --if-empty`). Правила
данных, API контекста и проверки на выгрузке кейса — в
[инструкции слоя данных](backend/apps/datasets/README.md); отчёт аудита — в
[docs/audit/](docs/audit/README.md).

## Парсер новостей

- **Тема — ключ кэша.** Свежая тема (моложе `NEWS_TOPIC_TTL_MINUTES`) отдаётся из базы,
  устаревшая догружается прямо во время запроса. Темы у компаний общие: на 85 тысяч компаний
  кейса их 316, поэтому нагрузка на источник растёт с числом тем, а не клиентов.
- **Холодный старт.** Выдача сохраняется постранично, а первые страницы всех тем идут к Яндексу
  раньше глубоких. На 14 холодных темах все получили статьи к 9-й секунде. Тему, которую уже
  грузит другой клиент, второй раз не грузят, а ждут.
- **Источники.** Основной — поиск Яндекс Новостей (dzen.ru/news), работает без VPN. Если
  Яндекс недоступен или показал капчу, парсер переходит на RSS-ленты Интерфакса, ТАСС, РБК,
  Коммерсанта, Ведомостей, РИА, Ленты, ЦБ и Банки.ру.
- **Глубина выдачи.** На запрос Яндекс отдаёт до 200 последних заметок: по редкой теме это
  весь месяц, по частой — одна-две недели. На графике сводки эти дни затенены.
- **Сюжеты.** Заметки разных изданий об одном событии склеиваются в один сюжет (`cluster_id`).
- **Worker** (`manage.py news_worker`):
  - импортирует данные;
  - держит свежими все темы компаний из данных (раз в 10 минут обновляет устаревшие), так что
    клиент в штатной работе первого поиска не ждёт;
  - скачивает тексты статей;
  - раз в сутки чистит старые данные.
- **Журнал.** Каждый поиск пишется в журнал вызовов (`ToolCall` в админке).

Ручки для сотрудников (Swagger — http://localhost:8080/api/docs/ после входа в админку;
без входа 401, клиентам 403):

| Ручка | Что делает |
|---|---|
| `GET /api/v1/companies/?large_only=true&q=…` | компании, крупные сверху |
| `GET /api/v1/companies/{id}/` | профиль, продукты банка, крупнейшие контрагенты |
| `GET /api/v1/companies/{id}/context/` | аудированный контекст с происхождением значений |
| `GET /api/v1/news/companies/{id}/topics/` | темы компании и почему они выбраны |
| `POST /api/v1/news/search/` | новости по `company_id`, `topics` или `keywords` |
| `GET /api/v1/news/articles/{id}/` | статья: оригинальная ссылка и текст |
| `GET /api/v1/news/topics/`, `GET /api/v1/news/status/` | кэш тем и состояние источников |
| `POST /api/v1/news/warmup/` | прогреть кэш (только администратор) |

Basic-аутентификацию API не принимает: через неё пароль можно было бы подбирать мимо
лимита на вход.

## Боевой запуск

1. `cp .env.example .env`, затем в `.env`:
   - `DJANGO_SECRET_KEY` — длинная случайная строка, `DJANGO_DEBUG=false`;
   - `DJANGO_ALLOWED_HOSTS` и `DJANGO_CSRF_TRUSTED_ORIGINS` — адрес сервиса;
   - за HTTPS-прокси — `DJANGO_SECURE_COOKIES=true`;
   - без демо-клиентов — пустой `DEMO_CLIENT_PASSWORD` и `DEMO_ACCOUNTS_VISIBLE=false`;
   - `LLM_API_KEY` команды; если основной шлюз недоступен, в `LLM_BASE_URL` —
     запасной `https://api.alfahack-gateway26.ru/v1`.
2. Данные: CSV в `data/raw/` и витрины аудита (см. «Данные кейса»).
3. `docker compose up --build -d --wait`.
4. Сотрудники — `manage.py createsuperuser`, клиенты — `manage.py create_client`.
5. Проверка: `/health/`, вход клиентом, сводка. В логе backend не должно быть строк
   «Этап графа … не удался».

Под нагрузку:

- **Новости.** Включите `NEWS_WARMUP_ENABLED=true`: worker прогреет все 316 тем (первый круг —
  минут 15–20) и будет держать их свежими. Сводка тогда не ждёт поиска.
- **ИИ-агент.** Сводок готовится `SUMMARY_CONCURRENCY` на процесс, остальные ждут и видят
  место в очереди. Потолок задаёт LLM-шлюз: сводка — около десяти обращений к модели за
  минуту. Вопросы идут отдельным пулом и за сводками не стоят.
- **Процессы и база.** `WEB_CONCURRENCY` — по числу ядер. У каждого процесса свой пул
  соединений до `DB_POOL_SIZE`. Postgres должен принимать не меньше
  `(WEB_CONCURRENCY + 1) × DB_POOL_SIZE`; в Compose — 200, этого хватает на два процесса
  backend и worker при пуле 60. Стримы шагов и потоки, ждущие Яндекс, берут соединение
  только на время запроса к базе.
- **Что дальше.** Для нескольких серверов: работы — в очередь в базе и в worker, загрузку тем —
  только в worker, общий кэш (Redis) для лимитов. Подробности — в `backend/apps/news/README.md`
  и `backend/apps/summaries/README.md`.

Сервисы стартуют по цепочке: здоровая БД → одноразовый `migrate` (миграции и демо-клиенты)
→ backend и worker → Nginx. Nginx отдаёт лендинг с корня, модуль — по `/app/`, статику
админки, а `/api/`, `/admin/` и `/health/` проксирует в Django. Вход ограничен 10 попытками
в минуту с адреса. Код backend работает от непривилегированного пользователя, порт HTTP
открыт только на localhost, БД наружу не публикуется. После новых миграций:
`docker compose build && docker compose run --rm migrate && docker compose up -d --wait`.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DJANGO_SECRET_KEY` | — | обязательный секрет Django |
| `DJANGO_DEBUG` | `false` | `true` только для разработки: Django сам отдаёт фронт |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` | — | адрес сервиса |
| `DJANGO_SECURE_COOKIES` | `false` | `true` за HTTPS: cookie сессии и CSRF только по HTTPS |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | — | доступ к БД |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `db`, `5432` | в Compose менять не нужно |
| `DATABASE_ENGINE`, `SQLITE_PATH` | PostgreSQL | `sqlite` — для локального запуска без PostgreSQL |
| `HTTP_PORT` | `8080` | порт Nginx на localhost |
| `WEB_CONCURRENCY` | `1` | процессов Uvicorn |
| `DB_POOL_SIZE` | `60` | соединений с PostgreSQL на процесс |
| `SUMMARY_CONCURRENCY` | `4` | сводок одновременно на процесс; остальные ждут в очереди |
| `DATA_DIR` | `data` | где лежат `raw/` и `processed/` |
| `DEMO_CLIENT_PASSWORD` | пусто | пароль демо-клиентов; пусто — их не создаём |
| `DEMO_ACCOUNTS_VISIBLE` | `false` | список демо-клиентов на экране входа |
| `LLM_API_KEY` | пусто | ключ шлюза для экспертных сводок |
| `LLM_BASE_URL`, `LLM_MODEL` | см. `.env.example` | шлюз и модель (`z-ai/glm-5.3-flash`) |
| `LLM_MAX_TOTAL_TOKENS` | `200000` в `.env.example` | потолок токенов на одну сводку |
| `LLM_CACHE_SECONDS` | `86400` | сколько хранить ответ модели на одинаковый запрос; `0` — не кэшировать |
| `LLM_TIMEOUT_SECONDS`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_REASONING_EFFORT`, `LLM_SCHEMA_REPAIRS` | см. `backend/agent/README.md` | тонкая настройка шлюза |
| `NEWS_WARMUP_ENABLED` | `false` | worker держит свежими все темы компаний; `false` — для показа живого поиска |
| `NEWS_TOPIC_TTL_MINUTES` | `60` | сколько минут тема считается свежей |
| `NEWS_WINDOW_DAYS` | `30` | за какой период ищем новости |
| `NEWS_SEARCH_BUDGET_SECONDS` | `8` | сколько поиск API ждёт загрузку тем |
| `NEWS_HTTP_TIMEOUT_SECONDS` | `15` | таймаут запросов к источникам |
| `NEWS_ENRICH_TOP_N` | `10` | для скольких первых статей выдачи качать текст |
| `NEWS_TIMEZONE` | `Europe/Moscow` | по какому времени считаются дни |
| `NEWS_RETENTION_DAYS` | `90` | сколько дней хранить статьи |
| `ACCOUNTS_TOKEN_TTL_MINUTES` | `60` | срок токена из `/api/v1/auth/token/` |
| `LOGIN_RATE`, `SUMMARY_RATE`, `QUESTION_RATE`, `STREAM_RATE`, `NEWS_SEARCH_RATE` | `10/min`, `30/hour`, `120/hour`, `300/hour`, `60/min` | лимиты на клиента |

`.env` исключён из Git и из контекста сборки Docker.

## Разработка

Локально без Docker (Python 3.12+), с SQLite:

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env && set -a && . ./.env && set +a
export DATABASE_ENGINE=sqlite DJANGO_DEBUG=true
cd backend && python manage.py migrate && python manage.py create_demo_clients
uvicorn config.asgi:application --reload --host 127.0.0.1 --port 8000
```

Запускайте через uvicorn, а не `runserver`: `runserver` не стримит шаги агента, они придут
пачкой в конце. Worker — отдельным процессом: `python manage.py news_worker`.

Проверки, как в CI:

```bash
ruff check backend scripts && ruff format --check backend scripts
pytest --cov=apps --cov-report=term-missing --cov-fail-under=80
node --test frontend/tests/*.test.mjs
docker compose up --build -d --wait
docker compose exec -T backend python manage.py makemigrations --check --dry-run
docker compose exec -T backend python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml
```

- **Окружение тестов.** Тесты не требуют `.env` и PostgreSQL: `pytest-django` берёт
  `config.settings_test` (SQLite). Тесты LLM идут на подменённом шлюзе, настоящая модель
  в них не вызывается.
- **CI** — четыре job: `tests` (SQLite), `data-postgres` (весь набор на PostgreSQL 17),
  `frontend` и `smoke` (ruff, сборка и запуск Compose, лендинг, модуль, закрытый Swagger).
- **Строки.** `.gitattributes` держит LF во всех файлах: с CRLF `entrypoint.sh` не
  запускается в контейнере.
- **Зависимости.** Runtime-зависимости закреплены в `requirements.txt` вместе
  с транзитивными. Сторонние компоненты и лицензии — в `THIRD_PARTY_NOTICES.md`.

```text
backend/
  config/          настройки, URL, ASGI
  apps/
    accounts/      клиенты: вход, токены, демо-клиенты, create_client
    companies/     компании из CSV кейса: профили, контрагенты, API
    datasets/      аудированный срез: версии, реестр ID, проверки импорта
    payments/      платёжные наблюдения и витрины
    news/          парсер: темы, источники, кэш, поиск, worker, API
    summaries/     сводки: шаги агента, стрим, проверка ссылок, вопросы, ИИ-агент
    analysis/      команды analyze_company и publish_analysis
  agent/           граф агентов: оркестратор, LLM-шлюз, промпты, схемы, отчёт
frontend/          модуль «Анализ бизнеса» (/app/) без сборки
landing/           лендинг команды (/): исходники React и готовая сборка dist/
scripts/           аудит данных и запуск отчёта
data/              локальные CSV и витрины (в git не попадают)
nginx/             proxy и статика
```
