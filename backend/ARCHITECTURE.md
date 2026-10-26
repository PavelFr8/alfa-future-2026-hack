# Устройство backend

## Карта приложений

![Модули backend и их зависимости](../assets/diagrams/backend-services.svg)

[Открыть карту крупнее](../assets/diagrams/backend-services.svg).

Django-приложения — модули одного backend. `news_worker` работает отдельным процессом
с собственным экземпляром парсера и общей PostgreSQL. `analysis` предоставляет команды
управления. `jury` и `cabinet` отвечают за страницы сотрудника и оформление админки.

Справочные API компаний и обычного поиска доступны любому вошедшему пользователю.
Привязка к компании и проверка владельца применяются к клиентским сводкам и диалогам.

Маршруты определены в [config/urls.py](config/urls.py). Модели и связи представлены
в [ER-диаграммах](DATABASE.md). Общая схема развёртывания — в [README](../README.md#как-работает-система).

## Сводки, ответы и события

![Внутренние сервисы сводок и ответов](../assets/diagrams/backend-summaries.svg)

[Открыть схему крупнее](../assets/diagrams/backend-summaries.svg).

[container.py](apps/summaries/container.py) собирает `RunService`, два pipeline,
`ExpertAgent`, парсер и пулы потоков. Очередь сводок, очередь ответов и пул чтения статей
разделены. При нескольких процессах Uvicorn лимиты потоков умножаются на число процессов.

`RunProgress` пишет события в БД, а SSE читает их по порядку. Разрыв соединения не отменяет
анализ; перезапуск процесса теряет очередь исполнения. [Жизненный цикл запроса](apps/summaries/README.md#схема-работы)
показывает переподключение, сохранение результата и ошибки.

`AnswerPipeline` передаёт интерфейс `ParserLookup`, но текущий `ExpertAgent.answer()`
использует сохранённые факты сводки и банковские основания. Новый поиск новостей в этом
обработчике не вызывается. [Реализация ответов](apps/summaries/infrastructure/followup.py).

Этапы экспертного анализа — на [схеме агента](agent/README.md#схема-работы),
подготовка корпуса и локальное ранжирование — на [схеме поиска PDF](agent/bank_search/README.md#схема-работы).

## Новости: поиск, обновление и worker

![Внутренние сервисы парсера](../assets/diagrams/backend-data.svg)

[Открыть схему крупнее](../assets/diagrams/backend-data.svg).

[NewsParser](apps/news/container.py) объединяет `NewsSearch`, `TopicLoader`, `TopicRefresher`,
`ArticleEnricher` и `Warmup`. Новости и состояния обновления хранятся в БД, поэтому
HTTP-запросы и worker видят общий кэш. `refreshing_until` координирует обновление тем.

Основной источник — `YandexNewsSource`; `RssFeedsSource` используется как резерв через
`FallbackSource`. Тексты скачивает `ArticleDownloader`. Worker обрабатывает ожидающие
статьи, прогревает темы и запускает очистку. [Настройки и правила парсера](apps/news/README.md).

## Импорт и версии данных

![Импорт и чтение профиля по версии данных](../assets/diagrams/backend-datasets.svg)

[Открыть схему крупнее](../assets/diagrams/backend-datasets.svg).

[Импорт](apps/datasets/importing.py) сверяет хеши и данные перед активацией среза.
`DatasetState.active` переключается транзакционно; готовый срез с тем же fingerprint
используется повторно. При наличии активного среза профиль собирается из его исходников
и витрин. Без среза используются `Company` и `Counterparty`.

[Worker](apps/news/management/commands/news_worker.py) выбирает импорт по наличию
`data/processed/audit-v1/manifest.json`. Если файла нет, но активный срез уже существует,
worker сохраняет его. [Подготовка исходных файлов](apps/datasets/README.md).

## Где менять поведение

| Область | Точки входа |
|---|---|
| Доступ и SSO | [permissions.py](apps/accounts/permissions.py), [authentication.py](apps/accounts/authentication.py), [bank_sso.py](apps/accounts/bank_sso.py) |
| Задания, отмена, очереди | [runs.py](apps/summaries/application/runs.py), [container.py](apps/summaries/container.py) |
| Подготовка сводки / ответа | [summary_pipeline.py](apps/summaries/application/summary_pipeline.py), [answer_pipeline.py](apps/summaries/application/answer_pipeline.py) |
| SSE и выдача PDF | [streaming.py](apps/summaries/api/streaming.py), [bank_materials.py](apps/summaries/api/bank_materials.py) |
| Профиль и показатели | [companies/services.py](apps/companies/services.py), [datasets/context.py](apps/datasets/context.py), [payments/services.py](apps/payments/services.py) |
| Парсер и фоновая работа | [news/container.py](apps/news/container.py), [news_worker.py](apps/news/management/commands/news_worker.py) |
| Агент, LLM и поиск PDF | [agent/container.py](agent/container.py), [orchestrator.py](agent/orchestrator.py), [bank_search/service.py](agent/bank_search/service.py) |
| Качество и кабинет | [quality/metrics.py](apps/quality/metrics.py), [jury/views.py](apps/jury/views.py), [cabinet/admin.py](apps/cabinet/admin.py) |
