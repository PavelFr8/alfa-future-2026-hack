// Apply the selected theme before first paint. Only the theme preference is stored.
(() => {
  const host = window.ALFA_ANALYTICS_CONTEXT?.theme;
  let theme = window.ALFA_ANALYTICS_CONFIG?.theme === 'dark' ? 'dark' : 'light';
  try { const saved = localStorage.getItem('alfa-presentation-theme'); if (['light', 'dark'].includes(saved)) theme = saved; } catch { /* Storage is optional. */ }
  if (['light', 'dark'].includes(host)) theme = host;
  document.documentElement.dataset.theme = theme;
})();
