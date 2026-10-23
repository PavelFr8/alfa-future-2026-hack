# Локальные данные

- `raw/` — три исходных CSV кейса.
- `processed/audit-v1/` — витрины и диагностические результаты аудита, manifest и сводки.

Содержимое исключено из Git и Docker build context. Скрипты находятся в `scripts/audit/`,
отчёт и notebook — в `docs/audit/`, исходный архив — в `artifacts/audit/source/`.

Пересчёт из корня проекта:

```bash
.venv/bin/python scripts/run_audit.py
```
