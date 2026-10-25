#!/bin/sh
# Готовит .env для сервера из .env.example: секреты случайные, адреса и пароли — из окружения.
#
#   DOMAIN=alfa-news.ru LLM_API_KEY=… DEMO_CLIENT_PASSWORD=… JURY_PASSWORD=… deploy/make-env.sh
#
# STAFF_DOMAIN по умолчанию — bank.<DOMAIN>. Уже существующий .env скрипт не трогает.
set -eu

cd "$(dirname "$0")/.."
: "${DOMAIN:?DOMAIN — домен модуля, например alfa-news.ru}"
: "${LLM_API_KEY:?LLM_API_KEY — ключ шлюза команды}"
: "${DEMO_CLIENT_PASSWORD:?DEMO_CLIENT_PASSWORD — пароль демо-клиентов из README}"
: "${JURY_PASSWORD:?JURY_PASSWORD — пароль жюри из README}"
STAFF_DOMAIN="${STAFF_DOMAIN:-bank.$DOMAIN}"

if [ -e .env ]; then
  echo ".env уже есть — удалите его сами, если хотите собрать заново." >&2
  exit 1
fi

secret() { openssl rand -hex 32; }

# Заменяет строку KEY=… или дописывает её в конец.
set_var() {
  awk -v key="$1" -v value="$2" '
    BEGIN { done = 0 }
    index($0, key "=") == 1 { print key "=" value; done = 1; next }
    { print }
    END { if (!done) print key "=" value }
  ' .env > .env.tmp && mv .env.tmp .env
}

cp .env.example .env
chmod 600 .env

set_var DJANGO_SECRET_KEY "$(secret)"
set_var DJANGO_DEBUG false
# 127.0.0.1 и backend — для проверок здоровья внутри Docker.
set_var DJANGO_ALLOWED_HOSTS "$DOMAIN,$STAFF_DOMAIN,localhost,127.0.0.1,backend"
set_var DJANGO_CSRF_TRUSTED_ORIGINS "https://$DOMAIN,https://$STAFF_DOMAIN"
set_var DJANGO_SECURE_COOKIES true
set_var DOMAIN "$DOMAIN"
set_var STAFF_DOMAIN "$STAFF_DOMAIN"
set_var PUBLIC_URL "https://$DOMAIN"
set_var POSTGRES_PASSWORD "$(secret)"
# 2 ядра и 4 ГБ: один процесс backend держит модели поиска (~1,2 ГБ), пул поменьше.
set_var WEB_CONCURRENCY 1
set_var DB_POOL_SIZE 20
set_var NEWS_WARMUP_ENABLED true
set_var DEMO_CLIENT_PASSWORD "$DEMO_CLIENT_PASSWORD"
set_var DEMO_ACCOUNTS_VISIBLE true
set_var JURY_LOGIN jury
set_var JURY_PASSWORD "$JURY_PASSWORD"
set_var BANK_SSO_SECRET "$(secret)"
set_var BANK_DEMO_ENABLED true
# Сводка — около 7 ₽: лимит не даст одному клиенту съесть дневной бюджет ключа.
set_var SUMMARY_RATE 6/hour
set_var LLM_API_KEY "$LLM_API_KEY"

echo "Готово: .env для https://$DOMAIN (админка — https://$STAFF_DOMAIN)."
[ -n "$(ls data/raw/*.csv 2>/dev/null)" ] || echo "Внимание: в data/raw нет CSV кейса." >&2
[ -f data/processed/bank-search/index.npz ] \
  || echo "Внимание: нет индекса аналитики банка — один раз запустите сервис bank-search." >&2
