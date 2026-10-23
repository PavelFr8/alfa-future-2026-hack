# Типографика

Используется **Alfa Interface Sans**, а не системный шрифт с переименованным CSS family.

Источник: [документация типографики Core DS](https://github.com/core-ds/core-components/blob/master/docs/typography.stories.mdx), раздел «Alfa Interface Sans». CDN указан в [tools/env-manager.mjs](https://github.com/core-ds/core-components/blob/master/tools/env-manager.mjs).

Файлы загружены 21.10.2026:

- Regular, 400: https://alfabank.servicecdn.ru/media/fonts/alfa-interface-sans_regular.woff2
- Medium, 500: https://alfabank.servicecdn.ru/media/fonts/alfa-interface-sans_medium.woff2
- Bold, 700: https://alfabank.servicecdn.ru/media/fonts/alfa-interface-sans_bold.woff2

Файлы находятся в public/fonts/ и копируются в dist/fonts/ при сборке Vite. Подключение — в src/styles.css, без сетевых запросов к CDN. Используются настоящие начертания 400, 500, 700; font-synthesis: none. Размеры адаптивные: крупная типографика на странице команды, спокойные банковские заголовки в модуле и основной текст 16 px.

Убраны рекламные заголовки, декоративные AI-иконки, микротекст прописными буквами, нумерация разделов и отдельная рекламная карточка компании. Форма данных компании удалена: профиль приходит из банковской сессии и не редактируется пользователем.

Это подключение официального шрифта в самостоятельном модуле; оно не означает интеграцию всей библиотеки React-компонентов банка или проверку в банковском приложении.
