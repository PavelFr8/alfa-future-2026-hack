# Встраивание в сайт или приложение

## Статический модуль

Разместить содержимое `dist/` на HTTPS origin, например в `/analytics/` с завершающим слешем. Готовый dist/ — результат сборки React + Vite. Для размещения сборка не нужна; для изменения исходников используйте pnpm install и pnpm build.

- `/analytics/` — визитка команды и демонстрационный путь в проект.
- `/analytics/analysis.html` — самостоятельная страница сводки с шапкой и историей текущей сессии.
- `/analytics/analysis.html?embed=1` — вид без отдельной банковской шапки и боковой панели для iframe/WebView.
- Старый адрес `/analytics/?embed=1` перенаправляет в тот же модуль для совместимости.
- Параметры URL **не содержат** токен, бизнес-контекст или текст запроса.

Редактировать `public/config.js` перед сборкой или `dist/config.js` при развёртывании:

```js
window.ALFA_ANALYTICS_CONFIG = Object.freeze({
  apiBaseUrl: '',
  summaryPath: '/api/v1/summaries',
  questionPath: '/api/v1/summaries/{id}/messages',
  timeoutMs: 120000,
  mode: 'api',
  parentOrigin: 'https://bank.example',
  theme: 'light'
});
```

`bank.example` — технический пример. Заменить точным origin согласованного хоста Альфы. Фактический origin банка и адрес API пока неизвестны.

## Веб-хост / iframe

```html
<iframe
  id="analytics"
  title="Анализ бизнеса"
  src="https://analytics.example/analysis.html?embed=1"
  style="width:100%;height:850px;border:0;border-radius:24px"
  allow="clipboard-write"
></iframe>
```

Высоту/прокрутку контролирует хост. На мобильном устройстве подходит высота доступной области экрана. Копирование зависит от Clipboard API и политики контейнера; скачивание имеет отдельную кнопку.

Модуль отправляет `ready` только если `parentOrigin` корректно настроен. Хост должен слушать событие **до** загрузки iframe:

```js
const frame = document.querySelector('#analytics');
const moduleOrigin = 'https://analytics.example';

window.addEventListener('message', event => {
  if (event.origin !== moduleOrigin || event.source !== frame.contentWindow) return;
  if (event.data?.type === 'alfa-analytics:ready') {
    frame.contentWindow.postMessage({
      type: 'alfa-analytics:init',
      payload: {
        theme: 'dark',
        companyContext: {
          name: 'Название компании'
        },
        userContext: {
          name: 'Имя пользователя',
          role: 'Бухгалтер'
        },
        accessToken: shortLivedModuleScopedToken
      }
    }, moduleOrigin);
  }
});
```

Использовать только краткоживущий токен, ограниченный этим модулем/API. Не передавать долгоживущие банковские или сервисные секреты. `accessToken` необязателен при same-origin cookie-сессии. Клиент не хранит токен в `localStorage`, `sessionStorage`, cookie или URL.

Повторная `init` сбрасывает текущие сводки и диалоги, чтобы смена пользователя/компании не показала данные предыдущей сессии. Это инициализация новой сессии, а не незаметное обновление токена. Для обновления токена без сброса понадобится отдельное согласованное событие.

Ответ модуля: `{ type: 'alfa-analytics:initialized' }`.

`companyContext.name`, `userContext.name` и `userContext.role` — необязательные подписи для отображения, до 160 символов. Они показываются без кнопки редактирования. Роль передаётся хостом как есть, без клиентского выбора или угадывания профессии. Неизвестный профиль остаётся пустым. Персонализацию готовит бэкенд по авторизованной сессии; эти подписи не отправляются в JSON запросов сводки и не используются для проверки доступа.

Для самостоятельной страницы банк может установить `window.ALFA_ANALYTICS_CONTEXT` до загрузки React-приложения тем же объектом `{ accessToken, companyContext, userContext, theme }`. Это оперативный контекст текущего сеанса, его нельзя вшивать с токеном в публичный статический `config.js`. При same-origin cookie-сессии токен не нужен. Для iframe работает описанный мост с проверкой родительского окна и origin, независимо от параметра оформления `embed`.

## Мобильный WebView

Использовать ту же HTTPS-страницу с `?embed=1`. Учтены маленькие экраны, safe area, светлая/тёмная темы, экранная клавиатура и вкладки сводки/диалога. На телефоне ввод использует 16 px на мобильном экране для предотвращения автоматического увеличения в iOS.

Прямой native bridge конкретного приложения Альфы пока неизвестен и не реализован. Для native WebView с HTTPS cookie-сессией API работает без iframe-моста. Для иного SSO необходимо реализовать адаптер согласованного native bridge. Текущий `postMessage`-мост предназначен для веб-родителя iframe и не выдаётся за банковский SDK.

## Размещение и доступ

- Сервер разрешает встраивание только с согласованных origin через CSP `frame-ancestors`.
- Настроить CSP `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self' https://API_ORIGIN; frame-ancestors https://HOST_ORIGIN` с реальными адресами окружения.
- Не использовать `X-Frame-Options: DENY` для страницы, которая должна встраиваться.
- Cross-origin API разрешает только origin модуля и заголовки `Content-Type`, `Authorization`, `Idempotency-Key`.
- Использовать `Cache-Control: no-store` для чувствительных API-ответов, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Content-Type-Options: nosniff`.
- Бэкенд обязан проверять пользователя, компанию и доступ к сводке независимо от клиентских данных.
- Локальный `serve.mjs` — превью, а не production-сервер и не аутентификация.

## Данные и история

Сводки и переписка находятся только в оперативной памяти вкладки. После обновления страницы история исчезает. Передача на сторонние сервисы, телеметрия и автоматическое сохранение отключены. Экспорт происходит только по нажатию пользователя и включает текст сводки и диалог.
