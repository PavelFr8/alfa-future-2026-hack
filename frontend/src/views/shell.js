// Каркас приложения: верхняя панель, история сводок слева и основная область.

import { h } from '../dom.js';
import { formatRelativeDay, formatTime, initials } from '../format.js';
import { icon } from '../icons.js';

const UNTITLED = {
  running: 'Сводка готовится…',
  failed: 'Не удалось подготовить',
  cancelled: 'Подготовка остановлена',
  done: 'Сводка',
};

export function brand() {
  return h('a', { class: 'brand', href: '#/', 'aria-label': 'Альфа-Бизнес — на главную' },
    h('span', { class: 'brand__mark', 'aria-hidden': 'true' }, 'А'),
    h('span', { class: 'brand__name' }, 'Альфа-Бизнес'));
}

export function createShell({ account, theme, onToggleTheme, onLogout }) {
  const main = h('main', { id: 'main', class: 'shell__main', tabindex: '-1' });
  const history = h('nav', { class: 'history', 'aria-label': 'История сводок' });
  const sidebar = h('aside', { class: 'sidebar', id: 'sidebar', 'aria-label': 'Сводки' },
    h('a', { class: 'button button--secondary button--block sidebar__new', href: '#/' }, icon('plus'), 'Новая сводка'),
    history,
    companyNote(account));
  const backdrop = h('div', { class: 'sidebar-backdrop', onClick: () => setDrawer(false) });
  const menuButton = h('button', {
    type: 'button',
    class: 'icon-button topbar__menu',
    'aria-label': 'История сводок',
    'aria-controls': 'sidebar',
    'aria-expanded': 'false',
    onClick: () => setDrawer(!document.body.classList.contains('drawer-open')),
  }, icon('menu'));
  const themeButton = h('button', { type: 'button', class: 'icon-button', onClick: onToggleTheme });
  const skipLink = h('a', { class: 'skip-link', href: '#main' }, 'К содержимому');
  // Обычный переход по #main поменял бы маршрут: фокус ставим сами.
  skipLink.addEventListener('click', (event) => {
    event.preventDefault();
    main.focus();
  });

  const menu = accountMenu(account, onLogout);
  const element = h('div', { class: 'shell' },
    skipLink,
    h('header', { class: 'topbar' },
      menuButton,
      brand(),
      h('span', { class: 'topbar__divider', 'aria-hidden': 'true' }),
      h('span', { class: 'topbar__product' }, 'Анализ бизнеса'),
      h('span', { class: 'topbar__spacer' }),
      themeButton,
      menu.element),
    h('div', { class: 'shell__body' }, sidebar, backdrop, main));

  function setDrawer(open) {
    document.body.classList.toggle('drawer-open', open);
    menuButton.setAttribute('aria-expanded', String(open));
  }

  function setTheme(value) {
    const dark = value === 'dark';
    themeButton.replaceChildren(icon(dark ? 'sun' : 'moon'));
    themeButton.setAttribute('aria-label', dark ? 'Светлая тема' : 'Тёмная тема');
  }

  function setHistory(summaries, activeId) {
    if (!summaries.length) {
      history.replaceChildren(h('p', { class: 'history__empty' }, 'Здесь появятся ваши сводки'));
      return;
    }
    const groups = new Map();
    for (const summary of summaries) {
      const label = formatRelativeDay(summary.created_at);
      groups.set(label, [...(groups.get(label) ?? []), summary]);
    }
    history.replaceChildren(...[...groups].map(([label, items]) =>
      h('div', { class: 'history__group' },
        h('p', { class: 'history__label' }, label),
        items.map((summary) => historyItem(summary, summary.id === activeId, account)))));
  }

  setTheme(theme);
  return {
    element,
    main,
    setHistory,
    setTheme,
    closeDrawer: () => setDrawer(false),
    destroy: menu.destroy,
  };
}

function historyItem(summary, active, account) {
  return h('a', {
    class: `history__item${active ? ' is-active' : ''}`,
    href: `#/s/${summary.id}`,
    'aria-current': active ? 'page' : null,
  },
  h('span', { class: 'history__title' }, shortTitle(summary, account)),
  h('span', { class: 'history__meta' }, statusMark(summary.status), formatTime(summary.created_at)));
}

// Компания в истории всегда одна и та же, поэтому её имя в начале заголовка не повторяем.
function shortTitle(summary, account) {
  if (!summary.title) return UNTITLED[summary.status] ?? UNTITLED.done;
  const prefix = `${account.company.title}: `;
  const rest = summary.title.startsWith(prefix) ? summary.title.slice(prefix.length) : summary.title;
  return rest.charAt(0).toUpperCase() + rest.slice(1);
}

function statusMark(status) {
  if (status === 'running') return h('span', { class: 'spinner spinner--tiny', 'aria-label': 'готовится' });
  if (status === 'failed') return icon('alert', 'history__warning');
  if (status === 'cancelled') return icon('minus');
  return null;
}

function companyNote(account) {
  return h('div', { class: 'sidebar__company' },
    h('span', { class: 'sidebar__company-icon' }, icon('building')),
    h('span', { class: 'sidebar__company-text' },
      h('span', { class: 'sidebar__company-title' }, account.company.title),
      h('span', { class: 'sidebar__company-sub' }, [account.company.region, account.role.title].filter(Boolean).join(' · '))));
}

function accountMenu(account, onLogout) {
  const panel = h('div', { class: 'account-menu__panel', hidden: true, role: 'menu', id: 'account-menu' },
    h('div', { class: 'account-menu__who' },
      h('span', { class: 'avatar avatar--large' }, initials(account.user.name)),
      h('span', { class: 'account-menu__lines' },
        h('strong', {}, account.user.name),
        h('span', {}, account.role.title),
        h('span', {}, account.company.title))),
    h('button', { type: 'button', class: 'account-menu__item', role: 'menuitem', onClick: onLogout }, icon('logout'), 'Выйти'));
  const button = h('button', {
    type: 'button',
    class: 'account-menu__button',
    'aria-haspopup': 'menu',
    'aria-expanded': 'false',
    'aria-controls': 'account-menu',
  },
  h('span', { class: 'avatar' }, initials(account.user.name)),
  h('span', { class: 'account-menu__name' }, account.user.name),
  icon('chevronDown'));
  const menu = h('div', { class: 'account-menu' }, button, panel);

  const setOpen = (open) => {
    panel.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    if (open) panel.querySelector('[role="menuitem"]').focus();
  };
  const closeOnOutsideClick = (event) => {
    if (!menu.contains(event.target)) setOpen(false);
  };
  button.addEventListener('click', () => setOpen(panel.hidden));
  document.addEventListener('pointerdown', closeOnOutsideClick);
  menu.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !panel.hidden) {
      setOpen(false);
      button.focus();
    }
  });
  return {
    element: menu,
    destroy: () => document.removeEventListener('pointerdown', closeOnOutsideClick),
  };
}
