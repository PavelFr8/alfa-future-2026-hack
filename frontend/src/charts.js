// Графики сводки из SVG и HTML, без библиотек. Значения и подписи — обычным текстом,
// цвет несут только метки. Стили — в styles/charts.css.

import { axisTicks, dayLabelIndexes } from './chart-math.js';
import { h, uid } from './dom.js';
import { formatNumber, formatShortDay } from './format.js';

const SVG_NS = 'http://www.w3.org/2000/svg';
// Отступы графика по дням: сверху место под подпись пика, слева — под деления оси.
const LAYOUT = { top: 24, plot: 150, axis: 28, lane: 16, left: 40, right: 16 };
const TOOLTIP_GAP = 14;
const PARTIAL_LABEL_WIDTH = 110;
// Уже этого подписи дат через неделю наезжают друг на друга.
const NARROW_WIDTH = 480;

function s(tag, attributes = {}, ...children) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  element.append(...children);
  return element;
}

const round = (value) => Math.round(value * 10) / 10;

// Треугольник события: вниз — риск, вверх — возможность. Форма различает их и без цвета.
function triangle(kind, x, y) {
  const tip = kind === 'risk' ? 4 : -4;
  return s('path', { class: `marker marker--${kind}`, d: `M${x - 5},${y - tip}L${x + 5},${y - tip}L${x},${y + tip}Z` });
}

export function markerIcon(kind) {
  return s('svg', { class: 'marker-icon', viewBox: '-6 -6 12 12', 'aria-hidden': 'true' }, triangle(kind, 0, 0));
}

// Карточка графика: заголовок, пояснение и, если есть таблица, переключатель на неё.
export function chartCard({ title, note = null, chart, legend = null, table = null }) {
  const titleId = uid('chart-title');
  const tableBox = table ? h('div', { class: 'chart-card__table', hidden: true }, table) : null;
  const toggle = table
    ? h('button', { type: 'button', class: 'chart-card__toggle', 'aria-pressed': 'false' }, 'Таблица')
    : null;
  toggle?.addEventListener('click', () => {
    const showTable = tableBox.hidden;
    tableBox.hidden = !showTable;
    chart.hidden = showTable;
    if (legend) legend.hidden = showTable;
    toggle.setAttribute('aria-pressed', String(showTable));
  });
  return h('section', { class: 'chart-card', 'aria-labelledby': titleId },
    h('header', { class: 'chart-card__header' },
      h('div', {},
        h('h3', { id: titleId, class: 'chart-card__title' }, title),
        note ? h('p', { class: 'chart-card__note' }, note) : null),
      toggle),
    chart, legend, tableBox);
}

export function statTile({ label, value, note = null, wide = false }, ...extra) {
  return h('div', { class: wide ? 'stat stat--wide' : 'stat' },
    h('span', { class: 'stat__label' }, label),
    h('strong', { class: 'stat__value' }, value),
    note ? h('span', { class: 'stat__note' }, note) : null,
    ...extra);
}

// Доля частей в целом: сегменты с зазором и подписи с числами под ними.
export function shareBar(parts) {
  const segments = parts.filter((part) => part.value > 0).map((part) => {
    const segment = h('span', { class: `share__segment share__segment--${part.key}` });
    segment.style.flexGrow = String(part.value);
    return segment;
  });
  return h('div', { class: 'share' },
    h('div', { class: 'share__track', 'aria-hidden': 'true' }, segments),
    h('ul', { class: 'share__legend' }, parts.map((part) =>
      h('li', { class: `share__item share__item--${part.key}` }, part.mark, part.label))));
}

// Горизонтальные полосы от общего нуля; длина — доля от самого большого значения.
export function barList(items) {
  const max = Math.max(1, ...items.map((item) => item.value));
  return h('ol', { class: 'bars' }, items.map((item, index) => {
    const fill = h('span', { class: 'bars__fill' });
    fill.style.setProperty('--share', String((item.value / max) * 100));
    fill.style.setProperty('--i', String(index));
    return h('li', { class: 'bars__row' },
      h('span', { class: 'bars__label', title: item.label }, item.label),
      h('span', { class: 'bars__value' }, formatNumber(item.value)),
      h('span', { class: 'bars__track' }, fill));
  }));
}

// Статьи по дням: площадь под линией и подписанный пик, ниже — дорожки с днями рисков
// и возможностей. Перекрестие с подсказкой ходит за мышью, а с клавиатуры — по стрелкам.
// Дни до partialBefore затенены: данные за них неполные.
export function timelineChart({ days, values, lanes, label, describeDay, partialBefore = 0 }) {
  const last = values.length - 1;
  // SVG перестраивается при смене ширины, а холст остаётся: его анимация не повторяется.
  const canvas = h('div', { class: 'timeline__canvas' });
  const tooltip = h('div', { class: 'chart-tooltip', role: 'status', hidden: true });
  const element = h('div', { class: 'timeline', tabindex: '0', role: 'group', 'aria-label': label }, canvas, tooltip);
  let geometry = null;
  let current = null;

  const resize = new ResizeObserver(() => {
    if (!element.isConnected) {
      // Уже нарисованный график убрали со страницы — следить больше не за чем.
      if (geometry) resize.disconnect();
      return;
    }
    const width = Math.round(element.clientWidth);
    if (width && width !== geometry?.width) render(width);
  });
  resize.observe(element);

  function render(width) {
    const ticks = axisTicks(Math.max(0, ...values));
    const step = (width - LAYOUT.left - LAYOUT.right) / Math.max(1, last);
    const x = (index) => round(LAYOUT.left + index * step);
    const y = (value) => round(LAYOUT.top + LAYOUT.plot - (value / ticks.at(-1)) * LAYOUT.plot);
    const baseline = y(0);
    const lanesTop = baseline + LAYOUT.axis;
    const height = lanesTop + LAYOUT.lane * 2;

    const line = values.map((value, index) => `${index ? 'L' : 'M'}${x(index)},${y(value)}`).join('');
    const peak = values.indexOf(Math.max(...values));
    const crosshair = s('line', { class: 'timeline__crosshair', y1: LAYOUT.top - 8, y2: height });
    const dot = s('circle', { class: 'timeline__dot', r: 4 });
    const pointer = s('g', { class: 'timeline__pointer', visibility: 'hidden' }, crosshair, dot);
    geometry = { width, step, x, y, pointer, crosshair, dot };

    canvas.replaceChildren(s('svg', { width, height, viewBox: `0 0 ${width} ${height}`, 'aria-hidden': 'true' },
      ...partialBand(partialBefore ? x(partialBefore) - step / 2 : 0, baseline),
      ...ticks.map((tick) => s('g', {},
        s('line', { class: tick ? 'timeline__grid' : 'timeline__baseline', x1: LAYOUT.left, x2: width - LAYOUT.right, y1: y(tick), y2: y(tick) }),
        s('text', { class: 'timeline__tick', x: LAYOUT.left - 8, y: y(tick) + 4, 'text-anchor': 'end' }, formatNumber(tick)))),
      ...dayLabelIndexes(values.length, width < NARROW_WIDTH ? 14 : 7).map((index) => s('text', {
        class: 'timeline__tick',
        x: x(index),
        y: baseline + 18,
        'text-anchor': index === last ? 'end' : 'middle',
      }, formatShortDay(days[index]))),
      s('path', { class: 'timeline__area', d: `${line}L${x(last)},${baseline}L${x(0)},${baseline}Z` }),
      s('path', { class: 'timeline__line', d: line }),
      s('circle', { class: 'timeline__peak', cx: x(peak), cy: y(values[peak]), r: 4 }),
      s('text', { class: 'timeline__peak-label', x: x(peak), y: y(values[peak]) - 10, 'text-anchor': peakAnchor(peak, last) },
        formatNumber(values[peak])),
      ...['risk', 'opportunity'].flatMap((kind, row) => {
        const laneY = lanesTop + LAYOUT.lane * row + LAYOUT.lane / 2;
        return [
          s('line', { class: 'timeline__lane', x1: LAYOUT.left, x2: width - LAYOUT.right, y1: laneY, y2: laneY }),
          ...lanes[kind].map((index) => triangle(kind, x(index), laneY)),
        ];
      }),
      pointer));
    if (current !== null) show(current);
  }

  function show(index) {
    current = Math.min(last, Math.max(0, index));
    if (!geometry) return;
    const { x, y } = geometry;
    geometry.crosshair.setAttribute('x1', x(current));
    geometry.crosshair.setAttribute('x2', x(current));
    geometry.dot.setAttribute('cx', x(current));
    geometry.dot.setAttribute('cy', y(values[current]));
    geometry.pointer.setAttribute('visibility', 'visible');
    tooltip.replaceChildren(describeDay(current));
    tooltip.hidden = false;
    // Подсказка встаёт сбоку от перекрестия, чтобы не закрывать сам день, и не выходит
    // за края графика — на узком телефоне ей может не хватить места сбоку.
    const onRight = x(current) < geometry.width / 2;
    const left = onRight ? x(current) + TOOLTIP_GAP : x(current) - TOOLTIP_GAP - tooltip.offsetWidth;
    tooltip.style.left = `${Math.max(0, Math.min(left, geometry.width - tooltip.offsetWidth))}px`;
  }

  function hide() {
    current = null;
    tooltip.hidden = true;
    geometry?.pointer.setAttribute('visibility', 'hidden');
  }

  element.addEventListener('pointermove', (event) => {
    if (!geometry) return;
    const offset = event.clientX - element.getBoundingClientRect().left - LAYOUT.left;
    show(Math.round(offset / geometry.step));
  });
  element.addEventListener('pointerleave', () => {
    if (document.activeElement !== element) hide();
  });
  element.addEventListener('focus', () => show(current ?? last));
  element.addEventListener('blur', hide);
  element.addEventListener('keydown', (event) => {
    const from = current ?? last;
    const next = { ArrowLeft: from - 1, ArrowRight: from + 1, Home: 0, End: last }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    show(next);
  });

  return element;
}

// Полоса под неполными днями; подпись — только если ей хватает места.
function partialBand(edge, baseline) {
  const width = edge - LAYOUT.left;
  if (width <= 0) return [];
  return [
    s('rect', { class: 'timeline__partial', x: LAYOUT.left, y: LAYOUT.top - 8, width, height: baseline - LAYOUT.top + 8 }),
    width > PARTIAL_LABEL_WIDTH
      ? s('text', { class: 'timeline__partial-label', x: LAYOUT.left + 8, y: LAYOUT.top + 16 }, 'неполные данные')
      : null,
  ].filter(Boolean);
}

// Подпись пика у края графика не должна вылезать за него.
function peakAnchor(index, last) {
  if (index <= 1) return 'start';
  if (index >= last - 1) return 'end';
  return 'middle';
}
