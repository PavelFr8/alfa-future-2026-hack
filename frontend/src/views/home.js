// Главная: кто вы, что отслеживаем для компании и кнопка новой сводки.

import { api } from '../api.js';
import { h } from '../dom.js';
import { count, formatAgo, formatDateTime, formatDay, formatRubles, formatShare, greeting } from '../format.js';
import { icon } from '../icons.js';

const TOPIC_KINDS = {
  industry: 'Отрасль',
  macro: 'Экономика',
  trade: 'Внешняя торговля',
  region: 'Регион',
  query: 'Запрос',
};

export function renderHome(main, { account, summaries, onStart }) {
  const controller = new AbortController();
  const topics = h('div', { class: 'topics' }, Array.from({ length: 6 }, () => h('div', { class: 'topic topic--skeleton skeleton' })));
  const lastReady = summaries.find((summary) => summary.status === 'done');
  const firstName = account.user.name.split(' ')[0];

  main.replaceChildren(h('div', { class: 'page home' },
    h('header', { class: 'home__header' },
      h('p', { class: 'home__date' }, formatDay(new Date())),
      h('h1', { class: 'home__title' }, `${greeting()}, ${firstName}`),
      h('p', { class: 'home__lead' }, `${account.company.title} · ${account.role.title}`)),
    h('div', { class: 'home__grid' }, startCard(lastReady, onStart), companyCard(account)),
    h('section', { class: 'home__section', 'aria-labelledby': 'topics-title' },
      h('div', { class: 'section-head' },
        h('h2', { id: 'topics-title', class: 'section-head__title' }, 'Что отслеживаем для вас'),
        h('p', { class: 'section-head__lead' }, 'Темы подобраны по данным компании в банке: отрасль, продукты, внешняя торговля, крупные контрагенты. Сводка ищет новости по каждой.')),
      topics)));

  loadTopics(topics, controller.signal);
  return () => controller.abort();
}

function startCard(lastReady, onStart) {
  return h('section', { class: 'card start-card', 'aria-labelledby': 'start-title' },
    h('div', { class: 'start-card__body' },
      h('h2', { id: 'start-title', class: 'start-card__title' }, 'Сводка за 30 дней'),
      h('p', { class: 'start-card__text' }, 'Соберу новости по вашим темам, отберу важное для компании и покажу риски и возможности — с источником для каждого вывода.'),
      h('button', { type: 'button', class: 'button button--primary button--large', onClick: onStart }, 'Получить сводку'),
      h('ul', { class: 'start-card__facts' },
        // Эксперт разбирает каждое событие отдельно, а ревьюер проверяет: живой замер — 9 минут.
        h('li', {}, icon('clock'), 'Около 10 минут'),
        h('li', {}, icon('eye'), 'Видно каждый шаг'),
        h('li', {}, icon('shield'), 'Только подтверждённые ссылки'))),
    lastReady
      ? h('a', { class: 'start-card__last', href: `#/s/${lastReady.id}` },
        icon('file'),
        h('span', { class: 'start-card__last-text' },
          h('span', { class: 'start-card__last-label' }, `Последняя сводка · ${formatDateTime(lastReady.created_at)}`),
          h('span', { class: 'start-card__last-title' }, lastReady.title)),
        icon('chevronRight'))
      : null);
}

function companyCard(account) {
  const { company, role } = account;
  const { scale, position } = company;
  const inGroup = scale?.group_members > 1;
  return h('section', { class: 'card company-card', 'aria-labelledby': 'company-title' },
    h('div', { class: 'company-card__head' },
      h('span', { class: 'company-card__icon' }, icon('building')),
      h('div', {},
        h('h2', { id: 'company-title', class: 'company-card__title' }, company.title),
        scale?.group_is_large ? h('span', { class: 'tag' }, inGroup ? 'Группа крупного бизнеса' : 'Крупный бизнес') : null)),
    h('dl', { class: 'company-card__facts' },
      fact('Отрасль', company.loaded ? `${company.industry} · ОКВЭД ${company.okved_code}` : 'Данные загружаются…'),
      scale ? fact('Масштаб', scaleText(scale)) : null,
      inGroup && scale.revenue !== null
        ? fact('Выручка компании', `${formatRubles(scale.revenue)} · ${formatShare(scale.share_of_group)} выручки группы`)
        : null,
      position ? fact('Место в отрасли', positionText(position)) : null,
      fact('Регион', place(company)),
      fact('Ваша роль', role.title)));
}

// Масштаб по разъяснению организаторов — по выручке группы, ориентир — свыше 15 млрд ₽.
function scaleText(scale) {
  if (scale.group_is_large === null) return 'Выручка части компаний группы неизвестна';
  const revenue = formatRubles(scale.group_revenue);
  if (scale.group_members === 1) {
    return scale.group_is_large
      ? `Крупный бизнес: выручка ${revenue}`
      : `Ниже ориентира крупного бизнеса (15 млрд ₽): выручка ${revenue}`;
  }
  const members = count(scale.group_members, 'компания', 'компании', 'компаний');
  return scale.group_is_large
    ? `Группа — крупный бизнес: ${members}, выручка ${revenue}`
    : `Группа ниже ориентира крупного бизнеса (15 млрд ₽): ${members}, выручка ${revenue}`;
}

function positionText(position) {
  const peers = count(position.companies, 'компании', 'компаний', 'компаний');
  return `${position.rank}-е по выручке из ${peers} ОКВЭД ${position.okved_code} в данных банка · ${formatShare(position.share)} их выручки`;
}

function fact(term, value) {
  return h('div', { class: 'company-card__fact' }, h('dt', {}, term), h('dd', {}, value));
}

// «Москва» и «г. Москва» — одно и то же, второй раз не пишем.
function place(company) {
  if (!company.region) return company.city || '—';
  const city = company.city.replace(/^г\.\s*/, '');
  return !city || city === company.region ? company.region : `${company.region}, ${company.city}`;
}

async function loadTopics(container, signal) {
  try {
    const topics = await api.topics();
    if (signal.aborted) return;
    container.replaceChildren(...topics.map(topicCard));
  } catch (error) {
    if (signal.aborted) return;
    const message = error.status === 409
      ? 'Данные компании ещё загружаются — темы появятся через минуту.'
      : error.message;
    container.replaceChildren(h('p', { class: 'topics__message' }, icon('info'), message));
  }
}

function topicCard(topic) {
  const kind = topic.kind === 'industry' && topic.weight < 1 ? 'Контрагенты' : TOPIC_KINDS[topic.kind];
  const [reason, ...more] = topic.reasons;
  const fresh = topic.freshness === 'fresh';
  return h('article', { class: 'topic' },
    h('p', { class: 'topic__kind' }, kind),
    h('h3', { class: 'topic__title' }, topic.title),
    h('p', { class: 'topic__reason' }, reason + (more.length ? ` и ещё ${more.length}` : '')),
    h('p', { class: `topic__fresh${fresh ? ' is-fresh' : ''}` },
      h('span', { class: 'topic__dot', 'aria-hidden': 'true' }),
      topic.fetched_at ? `Обновлено ${formatAgo(topic.fetched_at)}` : 'Загрузится при первой сводке'));
}
