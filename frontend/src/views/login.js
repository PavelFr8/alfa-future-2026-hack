// Вход клиента. В банке компанию и роль знает его система входа, здесь — учётка клиента.

import { api } from '../api.js';
import { h } from '../dom.js';
import { initials } from '../format.js';
import { icon } from '../icons.js';
import { brand } from './shell.js';

export function renderLogin(root, { onLoggedIn, notice = null }) {
  const login = h('input', {
    id: 'login', name: 'username', class: 'input', autocomplete: 'username',
    autocapitalize: 'none', spellcheck: 'false', required: true,
  });
  const password = h('input', {
    id: 'password', name: 'password', class: 'input', type: 'password',
    autocomplete: 'current-password', required: true,
  });
  const reveal = h('button', { type: 'button', class: 'input-action', 'aria-label': 'Показать пароль', 'aria-pressed': 'false' }, icon('eye'));
  const error = h('p', { class: 'form-error', role: 'alert', hidden: true });
  const submit = h('button', { type: 'submit', class: 'button button--primary button--large button--block' }, 'Войти');
  const demo = h('section', { class: 'demo-accounts', hidden: true, 'aria-labelledby': 'demo-title' });

  const form = h('form', { class: 'login-form', novalidate: true },
    h('h1', { class: 'login-form__title' }, 'Вход в «Анализ бизнеса»'),
    h('p', { class: 'login-form__lead' }, 'Сводка готовится для вашей компании и вашей роли в ней.'),
    notice ? h('p', { class: 'notice notice--warning' }, icon('alert'), h('span', {}, notice)) : null,
    field('login', 'Логин', login),
    field('password', 'Пароль', h('div', { class: 'input-wrap' }, password, reveal)),
    error,
    submit);

  root.replaceChildren(h('div', { class: 'login' },
    brandPanel(),
    h('div', { class: 'login__main' }, h('div', { class: 'login__card' }, form, demo))));

  reveal.addEventListener('click', () => {
    const shown = password.type === 'text';
    password.type = shown ? 'password' : 'text';
    reveal.setAttribute('aria-pressed', String(!shown));
    reveal.setAttribute('aria-label', shown ? 'Показать пароль' : 'Скрыть пароль');
    reveal.replaceChildren(icon(shown ? 'eye' : 'eyeOff'));
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!login.value.trim() || !password.value) {
      showError('Введите логин и пароль.');
      return;
    }
    setBusy(true);
    try {
      onLoggedIn(await api.login(login.value.trim(), password.value));
    } catch (failure) {
      showError(failure.message);
      password.select();
    } finally {
      setBusy(false);
    }
  });

  function showError(message) {
    error.textContent = message;
    error.hidden = false;
  }

  function setBusy(busy) {
    submit.disabled = busy;
    submit.replaceChildren(busy ? h('span', { class: 'spinner spinner--on-accent' }) : '', busy ? 'Входим…' : 'Войти');
  }

  loadDemoAccounts(demo, (account) => {
    login.value = account.login;
    error.hidden = true;
    password.focus();
  });
  login.focus();
  return () => {};
}

function field(id, label, control) {
  return h('div', { class: 'field' }, h('label', { class: 'field__label', for: id }, label), control);
}

function brandPanel() {
  return h('aside', { class: 'login__brand' },
    brand(),
    h('a', { class: 'button button--secondary', href: '/#team' }, 'Команда и презентация проекта'),
    h('div', { class: 'login__pitch' },
      h('h2', {}, 'Новости, которые влияют на ваш бизнес'),
      h('p', {}, 'Сводка по отрасли, рынкам и контрагентам компании — с рисками, возможностями и ссылкой на источник для каждого вывода.'),
      h('ul', { class: 'login__features' },
        feature('newspaper', 'Сотни изданий за месяц', 'Яндекс Новости и ленты крупных изданий'),
        feature('eye', 'Видно, как готовится сводка', 'Каждый шаг — на экране, с цифрами'),
        feature('shield', 'Выводы только со ссылками', 'Утверждение без источника в сводку не попадает'))),
    h('p', { class: 'login__foot' }, 'Прототип для кейса Альфа-Банка · Альфа Хак 2026'));
}

function feature(name, title, text) {
  return h('li', { class: 'login__feature' },
    h('span', { class: 'login__feature-icon' }, icon(name)),
    h('span', {}, h('strong', {}, title), h('span', {}, text)));
}

async function loadDemoAccounts(section, onPick) {
  let accounts;
  try {
    accounts = await api.demoAccounts();
  } catch {
    return; // список демо-клиентов — только подсказка, вход работает и без него
  }
  if (!accounts.length) return;
  section.hidden = false;
  section.replaceChildren(
    h('h2', { id: 'demo-title', class: 'demo-accounts__title' }, 'Демо-клиенты'),
    h('p', { class: 'demo-accounts__lead' }, 'Нажмите на клиента — логин подставится. Пароль у всех демо-клиентов общий.'),
    h('ul', { class: 'demo-accounts__list' }, accounts.map((account) =>
      h('li', {}, h('button', { type: 'button', class: 'demo-account', onClick: () => onPick(account) },
        h('span', { class: 'avatar' }, initials(account.name)),
        h('span', { class: 'demo-account__text' },
          h('span', { class: 'demo-account__company' }, account.company_title),
          h('span', { class: 'demo-account__role' }, `${account.role_title} · ${account.name}`)),
        h('span', { class: 'demo-account__login' }, account.login))))),
    // Демо-банк стенда подписывает ссылку за банк, и модуль открывается без пароля.
    h('a', { class: 'demo-accounts__bank', href: '/sso/demo-bank/' }, 'Войти из интернет-банка без пароля →'));
}
