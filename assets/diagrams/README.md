# Схемы реализации

SVG встроены в документацию и открываются отдельно для увеличения. Файлы содержат
векторные блоки, связи и текст; внешние шрифты и сервисы для отображения не нужны.

| Схема | Код, с которым сверять при изменениях |
|---|---|
| [Архитектура](architecture.svg) | [Docker Compose](../../docker-compose.yml), [контейнер зависимостей backend](../../backend/apps/summaries/container.py) |
| [Работа агента](agent-flow.svg) | [Граф](../../backend/agent/orchestrator.py), [экспертный процесс](../../backend/agent/expert_workflow.py), [интеграция агента](../../backend/apps/summaries/infrastructure/expert_agent.py) |
| [Подготовка PDF и поиск](bank-search.svg) | [Корпус](../../backend/agent/bank_search/corpus.py), [ранжирование](../../backend/agent/bank_search/index.py), [сервис поиска](../../backend/agent/bank_search/service.py) |
| [Жизненный цикл сводки](summary-lifecycle.svg) | [Задания](../../backend/apps/summaries/application/runs.py), [pipeline](../../backend/apps/summaries/application/summary_pipeline.py), [SSE](../../backend/apps/summaries/api/streaming.py), [переподключение клиента](../../frontend/src/run-stream.js) |

Схема агента описывает основной экспертный режим с новостными фактами. Условия
выхода и повторного ревью указаны отдельно; служебные повторы HTTP-запросов моделей
не развёрнуты. Цвета: фиолетовый — этапы с вызовами LLM, синий — данные,
зелёный — проверенный результат, жёлтый — альтернативный путь или ограничение.

## База данных и внутренние сервисы

- [ER-диаграммы с пояснениями](../../backend/DATABASE.md): все связи, пользователи и сводки, срезы и платежи, новости.
- [Карта backend и подробные схемы сервисов](../../backend/ARCHITECTURE.md): модули, очереди, парсер и импорт.

В `sources/` находятся исходники Graphviz для ER-диаграмм, парсера и импорта.
Для пересборки отдельной схемы при установленном Graphviz, из корня репозитория:

```bash
dot -Tsvg assets/diagrams/sources/database-clients.dot -o assets/diagrams/database-clients.svg
```

У остальных схем редактируемым исходником служит сам SVG. При изменении модели или
сервиса обновляйте соответствующие подписи, связи и SVG. Graphviz нужен только для
перерисовки; для просмотра документации достаточно готовых изображений.
