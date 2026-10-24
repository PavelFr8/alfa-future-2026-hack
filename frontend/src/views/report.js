// Готовая сводка: главное, новостной фон в цифрах, риски и возможности, действия, события
// и источники.
// Каждый вывод ссылается на статьи — сноска [n] открывает карточку источника.

import { h, safeUrl, toast } from '../dom.js';
import { toMarkdown } from '../export.js';
import { count, formatDateTime, formatDay, inOutlets } from '../format.js';
import { icon } from '../icons.js';
import { showSource } from '../popover.js';
import { coverageSection, periodDays } from './coverage.js';

const SOURCES_SHOWN = 8;
const IMPACTS = {
  risk: { label: 'Риск', icon: 'trendDown' },
  opportunity: { label: 'Возможность', icon: 'trendUp' },
  neutral: { label: 'Фон', icon: 'dot' },
};
const LEVELS = {
  risk: { high: 'Высокий риск', medium: 'Средний риск', low: 'Низкий риск' },
  opportunity: { high: 'Большой потенциал', medium: 'Заметный потенциал', low: 'Небольшой потенциал' },
};

export function citeButton(number, source) {
  const button = h('button', {
    type: 'button',
    class: 'cite',
    'aria-label': `Источник ${number}: ${source.publisher || source.domain}`,
    'aria-haspopup': 'dialog',
    'aria-expanded': 'false',
  }, String(number));
  button.addEventListener('click', () => showSource(button, source, number));
  return button;
}

export function renderReport(result, { chain, getMessages }) {
  const sources = indexSources(result);
  return h('article', { class: 'report', 'aria-labelledby': 'report-title' },
    header(result, chain, getMessages),
    result.generator === 'draft' ? draftNotice() : null,
    highlights(result, sources),
    coverageSection(result),
    ...(result.expert_analysis ? [expertCards(result.expert_sections)] : [
      findings(result, sources), actions(result, sources), events(result, sources)]),
    sourceList(result),
    h('p', { class: 'report__disclaimer' },
      'Сводка подготовлена автоматически по открытым источникам и не является инвестиционной рекомендацией.'));
}

export function reportSkeleton() {
  // Ширину ставим через element.style: атрибут style запрещён политикой CSP.
  const line = (width) => {
    const element = h('span', { class: 'skeleton skeleton--line' });
    element.style.width = `${width}%`;
    return element;
  };
  return h('div', { class: 'report-skeleton', 'aria-hidden': 'true' },
    h('div', { class: 'skeleton skeleton--title' }),
    line(64),
    h('div', { class: 'report-skeleton__cards' },
      h('div', { class: 'skeleton skeleton--card' }),
      h('div', { class: 'skeleton skeleton--card' })),
    line(92), line(86), line(70));
}

function indexSources(result) {
  const numbers = new Map(result.sources.map((source, index) => [source.id, index + 1]));
  const byId = new Map(result.sources.map((source) => [source.id, source]));
  const eventsById = new Map(result.events.map((event) => [event.id, event]));
  const cite = (articleId) => (numbers.has(articleId) ? citeButton(numbers.get(articleId), byId.get(articleId)) : null);
  return {
    cite,
    citeEvent: (eventId) => cite(eventsById.get(eventId)?.article_ids[0]),
    event: (eventId) => eventsById.get(eventId),
    source: (articleId) => byId.get(articleId),
  };
}

function header(result, chain, getMessages) {
  const { stats } = result;
  return h('header', { class: 'report__header' },
    h('p', { class: 'report__kicker' }, `Сводка · ${formatDateTime(result.generated_at)}`),
    h('h1', { id: 'report-title', class: 'report__title', tabindex: '-1' }, result.title),
    h('ul', { class: 'report__facts' },
      fact('clock', `За ${count(periodDays(result), 'день', 'дня', 'дней')}`),
      fact('newspaper', `${count(stats.articles, 'статья', 'статьи', 'статей')} ${inOutlets(stats.outlets)}`),
      fact('eye', `Для роли «${result.audience.title}»`)),
    chain,
    toolbar(result, getMessages));
}

function fact(name, text) {
  return h('li', { class: 'report__fact' }, icon(name), text);
}

function toolbar(result, getMessages) {
  const markdown = () => toMarkdown(result, getMessages());
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(markdown());
      toast('Сводка скопирована');
    } catch {
      toast('Не получилось скопировать. Скачайте сводку файлом.');
    }
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([markdown()], { type: 'text/markdown;charset=utf-8' }));
    const link = h('a', { href: url, download: `svodka-${result.generated_at.slice(0, 10)}.md` });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return h('div', { class: 'report__toolbar' },
    h('button', { type: 'button', class: 'button button--ghost button--small', onClick: copy }, icon('copy'), 'Копировать'),
    h('button', { type: 'button', class: 'button button--ghost button--small', onClick: download }, icon('download'), 'Скачать'),
    h('button', { type: 'button', class: 'button button--ghost button--small', onClick: () => window.print() }, icon('print'), 'Печать'));
}

function draftNotice() {
  return h('aside', { class: 'notice notice--info report__notice' },
    icon('info'),
    h('p', {},
      h('strong', {}, 'Черновой анализ. '),
      'ИИ-агент ещё подключается: события и источники настоящие, а влияние на компанию оценено по правилам. Проверяйте выводы по ссылкам.'));
}

function section(id, title, ...content) {
  return h('section', { class: 'report__section', 'aria-labelledby': id },
    h('h2', { id, class: 'report__section-title' }, title),
    ...content);
}

function highlights(result, sources) {
  if (!result.highlights.length) return null;
  return section('report-highlights', 'Главное',
    h('ul', { class: 'highlights' }, result.highlights.map((item) =>
      h('li', { class: `highlight highlight--${item.impact}` },
        h('span', { class: 'highlight__icon' }, icon(IMPACTS[item.impact].icon)),
        h('span', { class: 'highlight__text' }, item.text, ' ', item.event_ids.map((id) => sources.citeEvent(id))),
        impactTag(item.impact)))));
}

function impactTag(impact) {
  return h('span', { class: `tag tag--${impact}` }, IMPACTS[impact].label);
}

function findings(result, sources) {
  return section('report-findings', 'Риски и возможности',
    h('div', { class: 'findings' },
      findingColumn('Риски', 'risk', result.risks, sources),
      findingColumn('Возможности', 'opportunity', result.opportunities, sources)));
}

function findingColumn(title, kind, items, sources) {
  return h('div', { class: `findings__column findings__column--${kind}` },
    h('h3', { class: 'findings__title' }, icon(IMPACTS[kind].icon), title, h('span', { class: 'findings__count' }, String(items.length))),
    items.length
      ? items.map((item) => findingCard(item, kind, sources))
      : h('p', { class: 'findings__empty' }, kind === 'risk' ? 'Значимых рисков за период не видно.' : 'Явных возможностей за период не видно.'));
}

function findingCard(item, kind, sources) {
  return h('article', { class: `finding finding--${kind}` },
    h('span', { class: `level level--${item.level}` }, LEVELS[kind][item.level]),
    h('h4', { class: 'finding__title' }, item.title),
    h('p', { class: 'finding__text' }, item.description),
    h('p', { class: 'finding__action' }, icon('list'), h('span', {}, item.action)),
    h('div', { class: 'finding__events' },
      h('span', { class: 'finding__label' }, 'Основано на'),
      item.event_ids.map((id) => eventLink(sources.event(id)))));
}

function eventLink(event) {
  if (!event) return null;
  return h('button', {
    type: 'button',
    class: 'event-link',
    onClick: () => {
      const card = document.getElementById(`event-${event.id}`);
      card?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      card?.classList.add('is-flashing');
      setTimeout(() => card?.classList.remove('is-flashing'), 1600);
      card?.focus({ preventScroll: true });
    },
  }, h('span', { class: 'event-link__date' }, formatDay(event.date)), h('span', { class: 'event-link__title' }, event.title));
}

function actions(result, sources) {
  if (!result.actions.length) return null;
  return section('report-actions', 'Что сделать',
    h('ol', { class: 'actions' }, result.actions.map((action) =>
      h('li', { class: 'action' },
        h('span', { class: 'action__text' }, action.title),
        h('span', { class: 'action__cites' }, action.event_ids.map((id) => sources.citeEvent(id)))))));
}

function events(result, sources) {
  return section('report-events', `Ключевые события · ${result.events.length}`,
    h('div', { class: 'events' }, result.events.map((event) => eventCard(event, sources))));
}

function eventCard(event, sources) {
  const publishers = [...new Set(event.article_ids.map((id) => sources.source(id)?.publisher).filter(Boolean))];
  const main = sources.source(event.article_ids[0]);
  const url = main ? safeUrl(main.url) : null;
  return h('article', { class: 'event', id: `event-${event.id}`, tabindex: '-1' },
    h('div', { class: 'event__meta' },
      h('time', { datetime: event.date }, formatDay(event.date)),
      event.topic ? h('span', { class: 'event__topic' }, event.topic.title) : null,
      impactTag(event.impact)),
    h('h3', { class: 'event__title' },
      url ? h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, event.title) : event.title),
    event.summary ? h('p', { class: 'event__summary' }, event.summary) : null,
    event.why_it_matters
      ? h('p', { class: 'event__why' }, h('span', { class: 'event__why-label' }, 'Почему важно'), event.why_it_matters)
      : null,
    h('footer', { class: 'event__footer' },
      h('span', { class: 'event__outlets' }, publishers.join(' · ')),
      h('span', { class: 'event__cites' }, event.article_ids.map((id) => sources.cite(id)))));
}

function sourceList(result) {
  const items = result.sources.map((source, index) => {
    const url = safeUrl(source.url);
    return h('li', { class: 'source', id: `source-${index + 1}`, hidden: index >= SOURCES_SHOWN },
      h('span', { class: 'source__number' }, String(index + 1)),
      h('div', { class: 'source__body' },
        url
          ? h('a', { class: 'source__title', href: url, target: '_blank', rel: 'noopener noreferrer' }, source.title, icon('external'))
          : h('span', { class: 'source__title' }, source.title),
        h('p', { class: 'source__meta' }, [source.publisher, formatDay(source.published_at)].filter(Boolean).join(' · '))));
  });
  const hiddenCount = Math.max(0, items.length - SOURCES_SHOWN);
  const more = hiddenCount
    ? h('button', {
      type: 'button',
      class: 'button button--ghost button--small sources__more',
      onClick: (event) => {
        items.forEach((item) => { item.hidden = false; });
        event.currentTarget.remove();
      },
    }, `Показать все источники (${items.length})`)
    : null;
  return section('report-sources', 'Источники', h('ol', { class: 'sources' }, items), more);
}


function expertCards(sections) {
  return h('section', { class: 'expert-report' }, ...sections.map(block =>
    h('article', { class: 'event', id: block.id },
      h('h2', {}, block.title),
      ...block.paragraphs.map(p => h('p', { class: 'expert-text' }, p.text)),
      block.table ? h('table', {},
        h('thead', {}, h('tr', {}, ...block.table.headers.map(t => h('th', {}, t)))),
        h('tbody', {}, ...block.table.rows.map(row => h('tr', {}, ...row.map(t => h('td', {}, t)))))) : null,
      ...block.items.map(item => {
        const url = /^#expert-I[0-9]+$/.test(item.url || '') ? item.url : safeUrl(item.url);
        return h('p', {}, url ? h('a', { href: url, ...(url.startsWith('#') ? {} :
          { target: '_blank', rel: 'noopener noreferrer' }) }, item.text) : item.text);
      }))));
}
