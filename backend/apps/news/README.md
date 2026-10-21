# Парсер новостей: устройство и эксплуатация

## Устройство

```text
domain/          чистая логика без Django: темы и их подбор для компании (catalog),
                 статьи, склейка дублей (dedup), ранжирование (ranking)
application/     сценарии: поиск (search), загрузка темы (refresh), тексты статей
                 (enrichment), прогрев (warmup), запасной источник (fallback), чистка
                 и сводка состояния (maintenance); ports — что сценариям нужно снаружи
infrastructure/  Google News, RSS-ленты изданий, загрузка оригинала статьи
api/             DRF-ручки и сериализаторы
container.py     сборка парсера из настоящих адаптеров; тесты подменяют его через use_parser()
```

Поиск по компании:

1. Профиль компании раскладывается на темы с весами и `matched_by`.
2. Устаревшие темы догружаются параллельно, но ответ ждёт не дольше
   `NEWS_SEARCH_BUDGET_SECONDS`. Что не успело — в `pending_topics`, догрузится в фоне.
   Тему, которую уже грузит другой запрос или worker, никто не берёт второй раз:
   за это отвечает аренда `Topic.refreshing_until`.
3. Статьи периода склеиваются в события и ранжируются; первые `NEWS_ENRICH_TOP_N`
   ставятся в очередь на загрузку текста.
4. Вызов пишется в журнал `ToolCall`.

## Эксплуатация

| Задача | Как |
|---|---|
| Посмотреть состояние | `GET /api/v1/news/status/` (администратор) |
| Прогреть кэш вручную | `docker compose exec backend python manage.py news_warmup` или `POST /api/v1/news/warmup/` |
| Почистить старые данные | `docker compose exec backend python manage.py news_cleanup` (worker делает это сам раз в сутки) |
| Перезагрузить тему целиком | в админке очистить у темы «fetched at» — следующий запрос загрузит её заново |
| Логи | `docker compose logs -f worker backend` |

Сроки хранения: статьи — `NEWS_RETENTION_DAYS` (90 дней), темы по ключевым словам —
неделя без запросов, журнал вызовов — 30 дней.

### Снапшот кэша на случай, если источники лягут

Пока сеть работает, сохраните прогретый кэш, а на демо при необходимости загрузите его:

```bash
docker compose exec backend python manage.py dumpdata news --output /tmp/news.json
docker compose cp backend:/tmp/news.json data/processed/news-snapshot.json

docker compose cp data/processed/news-snapshot.json backend:/tmp/news.json
docker compose exec backend python manage.py loaddata /tmp/news.json
```

## Типичные проблемы

| Симптом | Причина и что делать |
|---|---|
| `status.using_backup_source: true`, новости только за последние сутки | Google News недоступен: из России без VPN он заблокирован. Парсер работает на лентах изданий и раз в 10 минут пробует Google снова |
| У тем `last_error` с 429 | Google ограничил частоту. Подождать; одновременных запросов к нему не больше 4 на процесс |
| Растёт `text_queue` | Worker не успевает или не запущен: `docker compose ps worker`, `docker compose logs worker` |
| Компаний нет | Нет CSV в `data/raw` или worker ещё импортирует: `docker compose logs worker` |
| Поиск отвечает 429 | Сработал лимит `NEWS_SEARCH_RATE` на пользователя |

## Ограничения и что делать при росте

- Worker должен быть один: очередь текстов не рассчитана на конкурентов.
- Счётчики лимита поиска живут в кэше Django, по умолчанию — в памяти процесса.
  При нескольких процессах backend подключите общий кэш (Redis или база).
- Проверка ссылок перед загрузкой статьи смотрит, во что резолвится хост, но от DNS rebinding
  не защищает. Для закрытия нужен транспорт httpx, который соединяется с проверенным IP.
- Сопоставление запроса с лентами — по основам слов, без морфологии; возможен шум.
