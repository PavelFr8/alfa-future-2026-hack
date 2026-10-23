// Оси и раскладка графиков — чистые функции, без DOM.

import { moscowDay } from './format.js';

const TICKS = 4;
const STEPS = [1, 2, 5, 10];
const LANE_IMPACTS = ['risk', 'opportunity'];

// Деления оси: круглый шаг (1, 2 или 5 × 10ⁿ) и обязательно целый — это количества статей.
export function axisTicks(max, count = TICKS) {
  if (max <= 0) return [0, 1];
  const rough = max / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, STEPS.map((multiplier) => multiplier * power).find((value) => value >= rough));
  const top = Math.ceil(max / step) * step;
  return Array.from({ length: Math.round(top / step) + 1 }, (_, index) => index * step);
}

// Подписываем каждый седьмой день (на узком графике — каждый четырнадцатый), считая
// от последнего: сегодняшний день подписан всегда.
export function dayLabelIndexes(count, every = 7) {
  const indexes = [];
  for (let index = count - 1; index >= 0; index -= every) indexes.unshift(index);
  return indexes;
}

// Дни, на которые пришлись риски и возможности, и все события по дням — для подсказки.
// Фоновые события на дорожки не выносим: их много, и они не требуют реакции.
export function eventLanes(days, events) {
  const position = new Map(days.map((day, index) => [day, index]));
  const lanes = { risk: [], opportunity: [], byDay: new Map() };
  for (const event of events) {
    const index = position.get(moscowDay(event.date));
    if (index === undefined) continue;
    lanes.byDay.set(index, [...(lanes.byDay.get(index) ?? []), event]);
    const lane = LANE_IMPACTS.includes(event.impact) ? lanes[event.impact] : null;
    if (lane && !lane.includes(index)) lane.push(index);
  }
  return lanes;
}
