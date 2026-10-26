# Развёртывание

Команды выполняются в Bash из корня проекта. Нужны Docker Compose v2, openssl, awk, DNS-записи двух
доменов на IP сервера и открытые порты 80/443. Конфигурация стенда рассчитана
на 2 ядра и 4 ГБ RAM (настройка шаблона, не гарантия производительности): один процесс backend, пул БД — 20 соединений.

## Первый запуск

1. Клонируйте репозиторий и выберите нужную версию.
2. Перенесите данные: `data/raw/`, `data/processed/audit-v1/` и
   `data/processed/bank-search/`. Если готовых витрин или индекса нет, подготовьте их
   по инструкциям [слоя данных](../backend/apps/datasets/README.md) и
   [банковского поиска](../backend/agent/bank_search/README.md).
3. Создайте `.env`:

   ```bash
   read -r -p 'Основной домен: ' DEPLOY_DOMAIN
   read -r -p 'Домен кабинета: ' DEPLOY_STAFF_DOMAIN
   read -r -s -p 'Ключ LLM: ' DEPLOY_LLM_KEY; printf '\n'
   read -r -s -p 'Пароль клиентов: ' DEPLOY_CLIENT_PASSWORD; printf '\n'
   read -r -s -p 'Пароль жюри: ' DEPLOY_JURY_PASSWORD; printf '\n'
   DOMAIN="$DEPLOY_DOMAIN" STAFF_DOMAIN="$DEPLOY_STAFF_DOMAIN" \
     LLM_API_KEY="$DEPLOY_LLM_KEY" DEMO_CLIENT_PASSWORD="$DEPLOY_CLIENT_PASSWORD" \
     JURY_PASSWORD="$DEPLOY_JURY_PASSWORD" deploy/make-env.sh
   unset DEPLOY_LLM_KEY DEPLOY_CLIENT_PASSWORD DEPLOY_JURY_PASSWORD
   ```

   Скрипт генерирует секреты, отключает DEBUG и включает HTTPS-cookie.
   Существующий `.env` не перезаписывает. `STAFF_DOMAIN` по умолчанию — `bank.<DOMAIN>`.
   Шаблон включает демо-банк и демо-учётки. Для установки без демо задайте
   `BANK_DEMO_ENABLED=false`, `DEMO_ACCOUNTS_VISIBLE=false` и очистите `DEMO_CLIENT_PASSWORD`.

4. Запустите сервисы:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.public.yml up --build -d --wait
   ```

Caddy получает сертификаты и проксирует запросы в Nginx. На основном домене открывается
лендинг и модуль `/app/`, на `STAFF_DOMAIN` — кабинет. Редирект `/admin/` с основного домена настроен
в [Caddyfile](Caddyfile); cookies кабинета и клиента разделены по хостам.

Если шлюз недоступен с сервера, проверьте соединение с `LLM_BASE_URL` и выберите
доступный шлюз кейса. Секреты и адреса задаются в `.env`.

## Проверка запуска

- `https://<DOMAIN>/health/` возвращает `{"status":"ok"}`.
- Клиент входит через `/sso/demo-bank/` или `/app/` и видит профиль компании.
- Сотрудник входит на `https://<STAFF_DOMAIN>/admin/`.
- Swagger доступен сотруднику на `https://<STAFF_DOMAIN>/api/docs/`.
- Worker закончил импорт, банковский индекс подготовлен, сводка содержит ссылки на источники.

Логи: `docker compose logs -f backend worker`. Причины неполного анализа видны
в [мониторинге](../backend/apps/quality/README.md), а не только в статусе health.

## Обновление и остановка

Перед перезапуском дождитесь завершения активных сводок: работы выполняются в памяти backend.
Обновите код до выбранной версии и повторите команду `up --build -d --wait` с обоими Compose-файлами.

```bash
docker compose -f docker-compose.yml -f docker-compose.public.yml stop
```

Остановка сохраняет контейнеры и данные. `down` удаляет контейнеры; `down --volumes`
также удаляет БД, сохранённые отчёты и сертификаты.

## Резервные копии

[backup-db.sh](backup-db.sh) создаёт сжатый `pg_dump`. По умолчанию копии лежат
в `~/backups`, срок хранения — 7 дней. Настройки: `BACKUP_DIR`, `BACKUP_KEEP_DAYS`.

```bash
deploy/backup-db.sh
```

Создайте каталог и получите строку для cron (стандартный путь копий `~/backups`):

```bash
mkdir -p "$HOME/backups"
printf '30 3 * * * "%s/deploy/backup-db.sh" >> "%s/backups/backup.log" 2>&1\n' "$PWD" "$HOME"
crontab -e
```

Вставьте выведенную строку в редактор cron один раз. У пользователя cron должен быть доступ к Docker.

Восстановление заменяет содержимое рабочей БД. Сервис db должен работать.
Команды остановят backend и worker, восстановят дамп и снова запустят сервисы:

```bash
read -r -p 'Полный путь к dump-файлу: ' RESTORE_FILE
test -f "$RESTORE_FILE" || exit 1
docker compose -f docker-compose.yml -f docker-compose.public.yml stop backend worker
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --exit-on-error' < "$RESTORE_FILE"
docker compose -f docker-compose.yml -f docker-compose.public.yml up -d --wait backend worker
```

Дамп не включает файлы `data/` и volume `analysis_reports`; их копируют отдельно.

## Нагрузка

`SUMMARY_CONCURRENCY` задаёт число одновременных сводок на процесс,
`WEB_CONCURRENCY` — число процессов backend. Каждый процесс загружает модели поиска
и имеет собственный пул БД. Учитывайте RAM, лимиты LLM-шлюза и соединения worker;
в Compose PostgreSQL настроен на 200 соединений. `NEWS_WARMUP_ENABLED=true` включает
фоновое обновление тем, чтобы сводки использовали готовый кэш новостей.
