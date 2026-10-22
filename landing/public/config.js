// Configure at deployment. Never place service secrets or long-lived tokens here.
window.ALFA_ANALYTICS_CONFIG = Object.freeze({
  apiBaseUrl: '',
  summaryPath: '/api/v1/summaries',
  questionPath: '/api/v1/summaries/{id}/messages',
  timeoutMs: 120000,
  mode: 'demo',
  parentOrigin: '',
  theme: 'light',
  // Наш модуль «Анализ бизнеса»: в Docker и локально он отдаётся по адресу /app/.
  analysisUrl: './app/'
});
