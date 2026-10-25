# Лендинг команды

React-версия фронта Савелия: команда → выбор формата → макет приложения или сайта Альфы.
Отдаётся с корня сайта. Кнопка «Анализ бизнеса» в макете ведёт в наш модуль `/app/`
(`frontend/`), а не во встроенный демо-модуль. Вход — как из интернет-банка: через
демо-банк стенда `/sso/demo-bank/`, без пароля (README проекта, «Вход из интернет-банка»).

## Как устроен вход в модуль

- `public/config.js` — адрес входа: `analysisUrl: './sso/demo-bank/'`. Если демо-банк
  выключен, он перенаправляет на обычный вход в `/app/`.
- `public/open-analysis.js` подключён в `index.html` и `analysis.html` до React. Адреса
  `#analysis-app`, `#analysis-site`, `analysis.html` и `?embed=1` он отправляет на
  `analysisUrl`. Исходники React при этом не менялись.
- Тема общая с модулем: оба хранят её в `localStorage` под ключом `alfa-presentation-theme`.

`docs/` — документация Савелия к встроенному демо-модулю аналитики (`src/Analytics.jsx`,
`src/lib/`). У нас вместо него открывается `/app/`, а его API описан в
`backend/apps/summaries/README.md`.

## Сборка

`dist/` — готовая сборка, в Docker и локально отдаётся она, Node для запуска не нужен.
После правок в `src/` или `public/` пересобрать и закоммитить `dist/`:

```sh
corepack pnpm@11.25.0 install --frozen-lockfile
corepack pnpm@11.25.0 build
corepack pnpm@11.25.0 test
```

Нужен Node.js 24.15+. Файлы из `public/` копируются в `dist/` как есть.
