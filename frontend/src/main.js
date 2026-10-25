// Точка входа: сессия, маршруты и тема. Маршруты в hash — так фронт работает
// с любого статического хостинга и в iframe банка.

import { api, onUnauthorized } from './api.js';
import { createSessionGuard } from './session-state.js';
import { h } from './dom.js';
import { renderHome } from './views/home.js';
import { renderLogin } from './views/login.js';
import { createShell } from './views/shell.js';
import { renderSummaryPage } from './views/summary-page.js';

// Тот же ключ, что у лендинга команды: тема, выбранная там, сохраняется и здесь.
const THEME_KEY = 'alfa-presentation-theme';
const app = document.getElementById('app');
const state = { account: null, summaries: [], shell: null, cleanup: null, activeId: null, notice: null };

const sessionGuard = createSessionGuard();
const sessionChannel = typeof BroadcastChannel === 'function'
  ? new BroadcastChannel('alfa-account-session') : null;
sessionChannel?.addEventListener('message', () => {
  if (state.account) signOut('Аккаунт изменён в другой вкладке. Войдите снова.');
});
boot();

async function boot() {
  onUnauthorized(() => {
    if (state.account) signOut('Сессия истекла. Войдите снова.');
  });
  window.addEventListener('hashchange', render);
  try {
    state.account = (await api.session()).account;
  } catch (error) {
    showUnavailable(error.message);
    return;
  }
  // История нужна главной сразу: на ней карточка последней сводки.
  if (state.account) await loadHistory();
  render();
}

function route() {
  const path = location.hash.replace(/^#/, '') || '/';
  if (path === '/login') return { name: 'login' };
  if (path === '/new') return { name: 'new' };
  const match = path.match(/^\/s\/([\w-]+)$/);
  return match ? { name: 'summary', id: match[1] } : { name: 'home' };
}

function render() {
  state.cleanup?.();
  state.cleanup = null;
  const current = route();

  if (!state.account) {
    state.shell = null;
    if (current.name !== 'login') history.replaceState(null, '', '#/login');
    document.title = 'Вход · Анализ бизнеса';
    state.cleanup = renderLogin(app, { onLoggedIn, notice: state.notice });
    state.notice = null;
    return;
  }
  if (current.name === 'login') {
    history.replaceState(null, '', '#/');
    render();
    return;
  }

  const shell = ensureShell();
  state.activeId = current.id ?? null;
  shell.setHistory(state.summaries, state.activeId);
  shell.closeDrawer();
  if (current.name === 'home') {
    document.title = 'Анализ бизнеса · Альфа-Бизнес';
    state.cleanup = renderHome(shell.main, {
      account: state.account,
      summaries: state.summaries,
      onStart: () => { location.hash = '#/new'; },
    });
  } else {
    document.title = 'Сводка · Анализ бизнеса';
    state.cleanup = renderSummaryPage(shell.main, {
      summaryId: current.id ?? null,
      account: state.account,
      onCreated,
      onChanged: refreshHistory,
    });
  }
  window.scrollTo(0, 0);
  shell.main.focus({ preventScroll: true });
}

function ensureShell() {
  if (!state.shell) {
    state.shell = createShell({
      account: state.account,
      theme: document.documentElement.dataset.theme,
      onToggleTheme: toggleTheme,
      onLogout: logout,
    });
    app.replaceChildren(state.shell.element);
  }
  return state.shell;
}

// Сервер создал сводку: адрес меняем без перерисовки, чтобы не прервать стрим.
function onCreated(summaryId) {
  history.replaceState(null, '', `#/s/${summaryId}`);
  state.activeId = summaryId;
  refreshHistory();
}

async function loadHistory() {
  try {
    const isCurrent = sessionGuard.ticket();
    const summaries = await api.summaries();
    if (isCurrent() && state.account) state.summaries = summaries;
  } catch {
    // история обновится при следующем переходе
  }
}

async function refreshHistory() {
  await loadHistory();
  state.shell?.setHistory(state.summaries, state.activeId);
}

async function onLoggedIn(account) {
  sessionGuard.reset();
  state.summaries = [];
  state.activeId = null;
  state.account = account;
  sessionChannel?.postMessage({ changed: true });
  await loadHistory();
  history.replaceState(null, '', '#/');
  render();
}

async function logout() {
  try {
    await api.logout();
  } catch {
    // выходим локально, даже если сервер не ответил
  }
  sessionChannel?.postMessage({ changed: true });
  signOut(null);
}

function signOut(notice) {
  sessionGuard.reset();
  state.activeId = null;
  state.cleanup?.();
  state.cleanup = null;
  state.shell?.destroy();
  state.shell = null;
  state.account = null;
  state.summaries = [];
  state.notice = notice;
  document.body.classList.remove('drawer-open');
  history.replaceState(null, '', '#/login');
  render();
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem(THEME_KEY, next);
  } catch {
    // тема просто не запомнится
  }
  state.shell?.setTheme(next);
}

function showUnavailable(message) {
  app.replaceChildren(h('div', { class: 'empty-page empty-page--full' },
    h('h1', {}, 'Сервис недоступен'),
    h('p', {}, message),
    h('button', { type: 'button', class: 'button button--primary', onClick: () => location.reload() }, 'Обновить страницу')));
}
