// Тема ставится до первой отрисовки, иначе в тёмной теме страница мигнёт белым.
(function () {
  var theme = null;
  try {
    theme = window.localStorage.getItem('alfa-presentation-theme');
  } catch (error) {
    theme = null;
  }
  if (theme !== 'light' && theme !== 'dark') {
    var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    theme = prefersDark ? 'dark' : 'light';
  }
  document.documentElement.dataset.theme = theme;
})();
