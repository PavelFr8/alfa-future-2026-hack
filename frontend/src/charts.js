// Графики сводки из SVG и HTML, без библиотек. Значения и подписи — обычным текстом,
// цвет несут только метки. Стили — в styles/charts.css.

import { axisTicks, dayLabelIndexes } from './chart-math.js';
import { h, uid } from './dom.js';
import { formatNumber, formatShortDay } from './format.js';

const SVG_NS = 'http://www.w3.org/2000/svg';
// Отступы графика по дням: сверху место под подпись пика, слева — под деления оси,
// снизу — под даты и ряд дней с событиями.
const LAYOUT = { top: 22, plot: 168, axis: 26, events: 20, left: 36, right: 2 };
// Столбец не толще 24 px, между соседними — зазор цвета фона.
const MAX_COLUMN = 24;
const COLUMN_GAP = 3;
const COLUMN_RADIUS = 4;
const TOOLTIP_GAP = 10;
const PARTIAL_LABEL_WIDTH = 120;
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

// Статьи по дням — столбцами, а под датами ряд дней, на которые пришлись риски
// и возможности. Подсказка ходит за мышью, а с клавиатуры — по стрелкам.
// Дни до partialBefore бледнее: данные за них неполные.
export function timelineChart({ days, values, lanes, label, describeDay, partialBefore = 0 }) {
  const last = values.length - 1;
  const hasEvents = lanes.risk.length + lanes.opportunity.length > 0;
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
    const step = (width - LAYOUT.left - LAYOUT.right) / values.length;
    const columnWidth = Math.max(2, Math.min(MAX_COLUMN, step - COLUMN_GAP));
    const center = (index) => round(LAYOUT.left + step * (index + 0.5));
    const y = (value) => round(LAYOUT.top + LAYOUT.plot - (value / ticks.at(-1)) * LAYOUT.plot);
    const baseline = y(0);
    const height = baseline + LAYOUT.axis + (hasEvents ? LAYOUT.events : 0);
    const peak = values.indexOf(Math.max(...values));
    // Подписи у краёв выравниваем по краю столбца, чтобы они не вылезали за график.
    const anchorAt = (index) => {
      if (index === 0) return { x: round(center(index) - columnWidth / 2), 'text-anchor': 'start' };
      if (index === last) return { x: round(center(index) + columnWidth / 2), 'text-anchor': 'end' };
      return { x: center(index), 'text-anchor': 'middle' };
    };

    const columns = values.map((value, index) => {
      // Даже одна статья видна: столбец не ниже 2 px.
      const top = value > 0 ? Math.min(y(value), baseline - 2) : baseline;
      const column = s('path', {
        class: index < partialBefore ? 'timeline__column timeline__column--partial' : 'timeline__column',
        d: columnPath(center(index), columnWidth, top, baseline),
      });
      column.style.setProperty('--i', String(index));
      return column;
    });
    const hover = s('rect', {
      class: 'timeline__hover',
      y: LAYOUT.top - 10,
      width: round(step),
      height: baseline - LAYOUT.top + 10,
      visibility: 'hidden',
    });
    geometry = { width, step, center, columns, hover };

    canvas.replaceChildren(s('svg', { width, height, viewBox: `0 0 ${width} ${height}`, 'aria-hidden': 'true' },
      hover,
      ...ticks.map((tick) => s('g', {},
        s('line', { class: tick ? 'timeline__grid' : 'timeline__baseline', x1: LAYOUT.left, x2: width - LAYOUT.right, y1: y(tick), y2: y(tick) }),
        s('text', { class: 'timeline__tick', x: LAYOUT.left - 10, y: y(tick) + 4, 'text-anchor': 'end' }, formatNumber(tick)))),
      ...partialMark(partialBefore ? round(LAYOUT.left + step * partialBefore) : 0, baseline),
      ...columns,
      s('text', { class: 'timeline__peak-label', y: y(values[peak]) - 8, ...anchorAt(peak) }, formatNumber(values[peak])),
      ...dayLabelIndexes(values.length, width < NARROW_WIDTH ? 14 : 7).map((index) => s('text', {
        class: 'timeline__tick',
        y: baseline + 18,
        ...anchorAt(index),
      }, formatShortDay(days[index]))),
      ...(hasEvents ? eventMarks(lanes, center, baseline + LAYOUT.axis + LAYOUT.events / 2) : [])));
    if (current !== null) show(current);
  }

  function show(index) {
    current = Math.min(last, Math.max(0, index));
    if (!geometry) return;
    const { center, step, columns, hover } = geometry;
    columns.forEach((column, day) => column.classList.toggle('is-active', day === current));
    hover.setAttribute('x', round(LAYOUT.left + step * current));
    hover.setAttribute('visibility', 'visible');
    tooltip.replaceChildren(describeDay(current));
    tooltip.hidden = false;
    // Подсказка встаёт сбоку от столбца, чтобы не закрывать его, и не выходит за края
    // графика — на узком телефоне ей может не хватить места сбоку.
    const onRight = center(current) < geometry.width / 2;
    const side = step / 2 + TOOLTIP_GAP;
    const left = onRight ? center(current) + side : center(current) - side - tooltip.offsetWidth;
    tooltip.style.left = `${Math.max(0, Math.min(left, geometry.width - tooltip.offsetWidth))}px`;
  }

  function hide() {
    current = null;
    tooltip.hidden = true;
    geometry?.columns.forEach((column) => column.classList.remove('is-active'));
    geometry?.hover.setAttribute('visibility', 'hidden');
  }

  element.addEventListener('pointermove', (event) => {
    if (!geometry) return;
    const offset = event.clientX - element.getBoundingClientRect().left - LAYOUT.left;
    show(Math.floor(offset / geometry.step));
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

// Столбец скруглён сверху и прям у оси: он растёт от нуля.
function columnPath(cx, width, top, bottom) {
  if (top >= bottom) return '';
  const left = round(cx - width / 2);
  const right = round(cx + width / 2);
  const radius = Math.min(COLUMN_RADIUS, width / 2, bottom - top);
  return `M${left},${bottom}V${round(top + radius)}Q${left},${top} ${round(left + radius)},${top}`
    + `H${round(right - radius)}Q${right},${top} ${right},${round(top + radius)}V${bottom}Z`;
}

// Граница неполных дней — тонкая вертикаль; подпись слева от неё, если ей хватает места.
function partialMark(edge, baseline) {
  if (edge <= LAYOUT.left) return [];
  return [
    s('line', { class: 'timeline__boundary', x1: edge, x2: edge, y1: LAYOUT.top - 10, y2: baseline }),
    edge - LAYOUT.left > PARTIAL_LABEL_WIDTH
      ? s('text', { class: 'timeline__partial-label', x: edge - 8, y: LAYOUT.top + 14, 'text-anchor': 'end' }, 'неполные данные')
      : null,
  ].filter(Boolean);
}

// Дни событий под датами. Риск и возможность в один день встают друг над другом: рядом
// они шире столбца и у края графика вылезли бы за него.
function eventMarks(lanes, center, rowY) {
  const both = new Set(lanes.risk.filter((index) => lanes.opportunity.includes(index)));
  return ['risk', 'opportunity'].flatMap((kind) => lanes[kind].map((index) => {
    const shift = both.has(index) ? (kind === 'risk' ? -5 : 5) : 0;
    return triangle(kind, center(index), rowY + shift);
  }));
}
