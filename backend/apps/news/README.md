# Парсер новостей: устройство и эксплуатация

## Устройство

```text
domain/          чистая логика без Django: темы и их подбор для компании (catalog),
                 статьи, склейка дублей (dedup), ранжирование (ranking)
application/     сценарии: поиск (search), загрузка темы (refresh), тексты статей
                 (enrichment), прогрев (warmup), запасной источник (fallback), чистка
                 и сводка состояния (maintenance); ports — что сценариям нужно снаружи
infrastructure/  Яндекс Новости, RSS-ленты изданий, загрузка оригинала статьи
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
| `status.using_backup_source: true`, новости только за последние сутки | Яндекс Новости недоступны или показали капчу. Парсер работает на лентах изданий и раз в 10 минут пробует Яндекс снова |
| У тем `last_error` про капчу или страницу входа | Яндекс посчитал запросы подозрительными. Подождать; одновременных запросов к нему не больше 2 на процесс. Если повторяется, временно выключить прогрев (`NEWS_WARMUP_ENABLED=false`) |
| В базе статьи со ссылками `news.google.com` | База осталась со времён Google News, такие ссылки больше не открываются. Удалить: `docker compose exec backend python manage.py shell -c "from apps.news.models import Article; Article.objects.filter(source_link__startswith='https://news.google.com').delete()"` |
| Растёт `text_queue` | Worker не успевает или не запущен: `docker compose ps worker`, `docker compose logs worker` |
| Компаний нет | Нет CSV в `data/raw` или worker ещё импортирует: `docker compose logs worker` |
| Поиск отвечает 429 | Сработал лимит `NEWS_SEARCH_RATE` на пользователя |

## Ограничения и что делать при росте

- Яндекс отдаёт на запрос не больше 200 последних заметок. По частым темам первая загрузка
  покрывает одну-две недели, а не весь месяц; дальше кэш копит статьи, и окно заполняется.
- Worker должен быть один: очередь текстов не рассчитана на конкурентов.
- Счётчики лимита поиска живут в кэше Django, по умолчанию — в памяти процесса.
  При нескольких процессах backend подключите общий кэш (Redis или база).
- Проверка ссылок перед загрузкой статьи смотрит, во что резолвится хост, но от DNS rebinding
  не защищает. Для закрытия нужен транспорт httpx, который соединяется с проверенным IP.
- Сопоставление запроса с лентами — по основам слов, без морфологии; возможен шум.
