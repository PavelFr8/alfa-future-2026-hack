// «Новостной фон» сводки: сколько писали о темах компании, когда и где. Цифры — из того же
// поиска, на котором построена сводка (поле coverage), графики их только показывают.

import { eventLanes } from '../chart-math.js';
import { barList, chartCard, markerIcon, shareBar, statTile, timelineChart } from '../charts.js';
import { h } from '../dom.js';
import { count, formatDay, formatNumber, formatWeekdayDay } from '../format.js';
import { icon } from '../icons.js';

const TOPICS_SHOWN = 8;
const TOOLTIP_EVENTS = 3;
const IMPACT_PARTS = [
  { key: 'risk', forms: ['риск', 'риска', 'рисков'] },
  { key: 'opportunity', forms: ['возможность', 'возможности', 'возможностей'] },
  { key: 'neutral', forms: ['фоновое', 'фоновых', 'фоновых'] },
];

export function periodDays(result) {
  return Math.round((Date.parse(result.period.to) - Date.parse(result.period.from)) / 86_400_000);
}

export function coverageSection(result) {
  const coverage = result.coverage?.by_day.length ? result.coverage : null;
  const section = h('section', { class: 'report__section coverage', 'aria-labelledby': 'report-coverage' },
    h('h2', { id: 'report-coverage', class: 'report__section-title' }, 'Новостной фон'),
    figures(result),
    // В сводках, подготовленных до появления графиков, есть только итоговые цифры.
    coverage ? timelineCard(result) : null,
    coverage ? h('div', { class: 'coverage__pair' }, topicsCard(coverage), outletsCard(result)) : null);
  revealOnScroll(section);
  return section;
}

function figures(result) {
  const { stats, coverage } = result;
  const topOutlet = coverage?.by_outlet[0]?.name;
  return h('div', { class: 'coverage__figures' },
    statTile({ label: 'Статей', value: formatNumber(stats.articles), note: `за ${count(periodDays(result), 'день', 'дня', 'дней')}` }),
    statTile({ label: 'Изданий', value: formatNumber(stats.outlets), note: topOutlet ? `чаще всех — ${topOutlet}` : null }),
    statTile({ label: 'Тем', value: formatNumber(stats.topics), note: 'следим для компании' }),
    impactTile(result));
}

function impactTile(result) {
  const parts = IMPACT_PARTS.map(({ key, forms }) => {
    const value = result.events.filter((event) => event.impact === key).length;
    return { key, value, mark: impactMark(key), label: count(value, ...forms) };
  });
  return statTile({
    label: 'Ключевые события',
    value: h('span', {}, formatNumber(result.events.length),
      h('span', { class: 'stat__of' }, ` из ${formatNumber(result.stats.events)} найденных`)),
    wide: true,
  }, shareBar(parts));
}

function impactMark(impact) {
  return impact === 'neutral' ? icon('dot') : markerIcon(impact);
}

function timelineCard(result) {
  const days = result.coverage.by_day.map((day) => day.date);
  const values = result.coverage.by_day.map((day) => day.articles);
  const lanes = eventLanes(days, result.events);
  const peak = values.indexOf(Math.max(...values));
  const { complete_from: completeFrom } = result.coverage;
  const partialBefore = Math.max(0, days.indexOf(completeFrom));
  const hasEvents = lanes.risk.length + lanes.opportunity.length > 0;
  const legend = hasEvents || partialBefore
    ? h('div', { class: 'chart-card__footer' },
      hasEvents
        ? h('ul', { class: 'chart-legend' },
          h('li', {}, markerIcon('risk'), 'Риск'),
          h('li', {}, markerIcon('opportunity'), 'Возможность'),
          h('li', { class: 'chart-legend__note' }, 'дни ключевых событий'))
        : null,
      partialBefore
        ? h('p', { class: 'chart-card__more' },
          `До ${formatDay(completeFrom)} столбцы бледнее: по самым обсуждаемым темам поиск берёт 200 свежих статей, и эти дни посчитаны не полностью.`)
        : null)
    : null;
  return chartCard({
    title: 'Публикации по дням',
    note: `Больше всего — ${formatDay(days[peak])}: ${count(values[peak], 'статья', 'статьи', 'статей')}`,
    chart: timelineChart({
      days,
      values,
      lanes,
      label: 'Публикации по дням. Стрелки влево и вправо — переход по дням.',
      describeDay: (index) => dayDetails(days[index], values[index], lanes.byDay.get(index) ?? []),
      partialBefore,
    }),
    legend,
    table: timelineTable(days, values, lanes),
  });
}

// Подсказка к дню: сначала число, потом день недели с датой и события этого дня.
function dayDetails(day, articles, events) {
  const shown = events.slice(0, TOOLTIP_EVENTS);
  return h('div', {},
    h('p', { class: 'chart-tooltip__value' }, count(articles, 'статья', 'статьи', 'статей')),
    h('p', { class: 'chart-tooltip__label' }, formatWeekdayDay(day)),
    shown.length
      ? h('ul', { class: 'chart-tooltip__events' }, shown.map((event) =>
        h('li', { class: 'chart-tooltip__event' }, impactMark(event.impact), h('span', {}, event.title))))
      : null,
    events.length > shown.length
      ? h('p', { class: 'chart-tooltip__more' }, `и ещё ${count(events.length - shown.length, 'событие', 'события', 'событий')}`)
      : null);
}

function timelineTable(days, values, lanes) {
  return h('table', { class: 'chart-table' },
    h('thead', {}, h('tr', {},
      h('th', { scope: 'col' }, 'День'),
      h('th', { scope: 'col' }, 'Статей'),
      h('th', { scope: 'col' }, 'Ключевые события'))),
    h('tbody', {}, days.map((day, index) => h('tr', {},
      h('td', {}, formatDay(day)),
      h('td', {}, formatNumber(values[index])),
      h('td', {}, (lanes.byDay.get(index) ?? []).map((event) => event.title).join('; '))))));
}

function topicsCard(coverage) {
  const shown = coverage.by_topic.slice(0, TOPICS_SHOWN);
  const rest = coverage.by_topic.length - shown.length;
  return chartCard({
    title: 'О чём пишут',
    note: 'Сюжетов по темам компании: перепечатки одной новости считаются один раз',
    chart: barList(shown.map((topic) => ({ label: topic.title, value: topic.stories }))),
    legend: rest > 0 ? h('p', { class: 'chart-card__more' }, `и ещё ${count(rest, 'тема', 'темы', 'тем')}`) : null,
  });
}

function outletsCard(result) {
  return chartCard({
    title: 'Кто пишет',
    note: `Самые активные издания из ${formatNumber(result.stats.outlets)}`,
    chart: barList(result.coverage.by_outlet.map((outlet) => ({ label: outlet.name, value: outlet.articles }))),
  });
}

// Графики дорисовываются, когда до них доскроллили, — иначе анимация прошла бы за кадром.
function revealOnScroll(element) {
  const observer = new IntersectionObserver((entries) => {
    if (!entries.some((entry) => entry.isIntersecting)) return;
    element.classList.add('is-visible');
    observer.disconnect();
  }, { threshold: 0.15 });
  observer.observe(element);
}
