# Локальные данные

| Каталог | Назначение |
|---|---|
| `raw/` | Три CSV кейса |
| `raw/analyzy-alfa/` | PDF аналитики и одноимённые постраничные TXT |
| `processed/audit-v1/` | Расчётные витрины, проверки и manifest |
| `processed/bank-search/` | Индекс, модели и токенизаторы банковского поиска |

Данные исключены из Git и Docker build context; Compose подключает их через volumes.
[Подготовка CSV и витрин](../backend/apps/datasets/README.md#подготовка-и-запуск),
[подготовка PDF и индекса](../backend/agent/bank_search/README.md#подготовка).
Скрипты расчёта находятся в [scripts/audit/](../scripts/audit/).
