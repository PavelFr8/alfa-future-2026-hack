# Учётные записи и вход

Клиентская учётка связана с компанией и ролью через `ClientAccount`.
Сервер берёт их из учётки; клиент читает только свои сводки и диалоги.
Роли: `ceo`, `cfo`, `accountant`, `procurement`, `engineer`.

## Создание пользователей

В Docker сервис `migrate` создаёт демо-клиентов при заданном `DEMO_CLIENT_PASSWORD`
и сотрудника жюри при заданном `JURY_PASSWORD`. Логин сотрудника — `JURY_LOGIN`,
по умолчанию `jury`. Демо-учётки описаны в [сценарии показа](../../../deploy/DEMO.md).

После импорта компании обычного клиента создают в кабинете: «Компании» → «Завести клиента» или командой:

```bash
docker compose exec backend python manage.py create_client ivanov \
  --company U_75778 --role cfo --title 'ИТ-сервисная компания' --name 'Иван Иванов'
```

Сгенерированный пароль команда печатает один раз. Для администратора:

```bash
docker compose exec backend python manage.py createsuperuser
```

## API и Swagger

| Адрес | Назначение |
|---|---|
| `GET /api/v1/auth/session/` | Текущая сессия и CSRF-cookie |
| `POST /api/v1/auth/login/` | Вход по логину и паролю |
| `POST /api/v1/auth/logout/` | Выход |
| `POST /api/v1/auth/token/` | Bearer-токен |
| `GET /api/v1/auth/demo-accounts/` | Список демо-клиентов при `DEMO_ACCOUNTS_VISIBLE=true` |
| `GET /api/v1/me/`, `GET /api/v1/me/topics/` | Профиль клиента и темы компании |
| `/api/docs/` | Swagger UI |
| `/api/schema/` | OpenAPI-схема |

Swagger и схема требуют `is_staff`: сессия сотрудника на том же хосте или Basic-вход
через диалог браузера. Без входа — 401, клиенту — 403. Рабочий API использует сессию
с CSRF-защитой либо Bearer-токен; Basic-вход предназначен только для документации.
Срок Bearer-токена задаётся `ACCOUNTS_TOKEN_TTL_MINUTES`, по умолчанию 60 минут.

## Права доступа

- Сводки, диалоги и отзывы доступны их владельцу; компанию и роль для анализа берёт сервер.
- API компаний и обычного поиска новостей требуют аутентификации, но не ограничены
  компанией учётной записи. Это справочные API текущей реализации.
- Мониторинг, прогрев/статус парсера и Swagger требуют сотрудника.
- Выдача PDF требует клиентской учётной записи.

## Пример входа через curl

Нужны запущенное приложение, созданный пользователь, Bash, curl и jq.
Выполните из любого каталога. По умолчанию используется локальный Docker-адрес;
для другого адреса сначала задайте `API_BASE` в окружении.

```bash
export API_BASE="${API_BASE:-http://localhost:8080}"
API_COOKIES=$(mktemp)
export API_COOKIES
read -r -p 'Логин: ' API_USER
read -r -s -p 'Пароль: ' API_PASSWORD
printf '\n'
curl --fail --silent --show-error -c "$API_COOKIES" \
  "$API_BASE/api/v1/auth/session/" > /dev/null
API_CSRF=$(awk '$6 == "csrftoken" {print $7}' "$API_COOKIES")
jq -n --arg username "$API_USER" --arg password "$API_PASSWORD" \
  '{username: $username, password: $password}' |
  curl --fail --silent --show-error -b "$API_COOKIES" -c "$API_COOKIES" \
    -H 'Content-Type: application/json' -H "X-CSRFToken: $API_CSRF" \
    -H "Referer: $API_BASE/" --data-binary @- "$API_BASE/api/v1/auth/login/"
unset API_PASSWORD API_CSRF
```

Дальнейшие запросы в том же терминале используют `-b "$API_COOKIES"`.
Для изменяющих запросов перечитайте `csrftoken` из cookie-файла: после входа он меняется.
Получение Bearer-токена требует именно клиентской учётки и авторизованного запроса,
а не передачи логина и пароля в `/auth/token/`.
После завершения работы удалите временный файл: `rm -f "$API_COOKIES"`.

## Вход из интернет-банка

Банк подписывает JWT алгоритмом HS256 с общим секретом `BANK_SSO_SECRET`
и открывает `/sso/bank/?token=<JWT>`.

| Поле | Значение |
|---|---|
| `iss`, `aud` | `alfa-bank`, `news-analytics` |
| `sub` | Идентификатор клиента, используемый как логин |
| `company_id` | Идентификатор компании из данных |
| `role` | Одна из ролей клиента |
| `iat`, `exp` | Время выдачи и окончания действия; срок не более пяти минут |
| `jti` | Уникальный идентификатор одноразовой ссылки |
| `company_title`, `name` | Необязательные название компании и имя клиента |

После проверки подписи модуль создаёт или обновляет клиента и открывает сессию.
Повторное использование `jti` отклоняется. Учётка сотрудника через этот вход недоступна.
Входы сохраняются в `BankLogin`; реализация — [bank_sso.py](bank_sso.py).

При `BANK_DEMO_ENABLED=true` страница `/sso/demo-bank/` подписывает ссылки для демо-клиентов.
Кнопка «Открыть модуль как клиент» в кабинете использует тот же механизм.
Для ссылок из кабинета на отдельном домене задайте `PUBLIC_URL` адресом модуля.

Встраивание в iframe требует разрешения адреса банка в `frame-ancestors` Nginx
и согласованной политики cookies. Обычный вход по ссылке работает в отдельной вкладке.
