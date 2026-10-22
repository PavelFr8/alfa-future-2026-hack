// Вход в «Анализ бизнеса» ведёт в наш модуль (analysisUrl в config.js), а не во встроенный
// демо-модуль. Скрипт подключён до React, поэтому его обработчик срабатывает первым.
// Адреса модуля те же, что разбирает readRoute в src/data.js.
(() => {
  const target = window.ALFA_ANALYTICS_CONFIG?.analysisUrl;
  if (!target) return;

  const isAnalysis = () =>
    /^#\/?analysis(-app|-site)?$/.test(window.location.hash)
    || /\/analysis(\.html)?\/?$/.test(window.location.pathname)
    || new URLSearchParams(window.location.search).get('embed') === '1';

  const open = () => {
    if (!isAnalysis()) return;
    // Пока браузер уходит на новый адрес, встроенный модуль не должен мелькнуть.
    document.documentElement.style.visibility = 'hidden';
    window.location.replace(target);
  };

  open();
  window.addEventListener('hashchange', open);
  // По кнопке «Назад» браузер может достать страницу из кэша уже скрытой и со встроенным
  // модулем внутри — перезагружаем её начисто.
  window.addEventListener('pageshow', (event) => {
    if (event.persisted) window.location.reload();
  });
})();
