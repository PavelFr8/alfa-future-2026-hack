#!/bin/sh
# Копия базы стенда: pg_dump в сжатом формате в ~/backups, хранятся последние семь дней.
# Запуск по cron раз в сутки:
#   30 3 * * * /home/admin/git/alfa-future-2026-hack/deploy/backup-db.sh >> /home/admin/backups/backup.log 2>&1
# Восстановление:
#   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < db-….dump
set -eu

cd "$(dirname "$0")/.."
DIR="${BACKUP_DIR:-$HOME/backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-7}"
FILE="$DIR/db-$(date +%Y-%m-%d-%H%M).dump"
mkdir -p "$DIR"
# Недописанная копия при сбое не должна остаться рядом с целыми.
trap 'rm -f "$FILE.tmp"' EXIT

# Сжатый формат pg_dump: код выхода сохраняется, в отличие от конвейера через gzip.
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$FILE.tmp"
mv "$FILE.tmp" "$FILE"
find "$DIR" -name 'db-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "$(date '+%F %T') $FILE $(du -h "$FILE" | cut -f1)"
