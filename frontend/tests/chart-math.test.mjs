import assert from 'node:assert/strict';
import { test } from 'node:test';

import { axisTicks, dayLabelIndexes, eventLanes } from '../src/chart-math.js';

test('axis ticks are round numbers and cover the maximum', () => {
  assert.deepEqual(axisTicks(64), [0, 20, 40, 60, 80]);
  assert.deepEqual(axisTicks(7), [0, 2, 4, 6, 8]);
  assert.deepEqual(axisTicks(100), [0, 50, 100]);
});

test('counts never get fractional ticks', () => {
  assert.deepEqual(axisTicks(1), [0, 1]);
  assert.deepEqual(axisTicks(3), [0, 1, 2, 3]);
  assert.deepEqual(axisTicks(0), [0, 1]);
});

test('day labels go weekly back from the last day, so today is always signed', () => {
  assert.deepEqual(dayLabelIndexes(31), [2, 9, 16, 23, 30]);
  assert.deepEqual(dayLabelIndexes(5), [4]);
  assert.deepEqual(dayLabelIndexes(31, 14), [2, 16, 30]);
});

test('events land on their day, neutral background news stays off the lanes', () => {
  const days = ['2026-10-19', '2026-10-20', '2026-10-21'];
  const events = [
    { id: 'a', date: '2026-10-20T09:00:00+03:00', impact: 'risk' },
    { id: 'b', date: '2026-10-20T15:00:00+03:00', impact: 'opportunity' },
    { id: 'c', date: '2026-10-21T10:00:00+03:00', impact: 'neutral' },
    { id: 'd', date: '2026-09-01T10:00:00+03:00', impact: 'risk' },
  ];

  const lanes = eventLanes(days, events);

  assert.deepEqual(lanes.risk, [1]);
  assert.deepEqual(lanes.opportunity, [1]);
  assert.deepEqual(lanes.byDay.get(1).map((event) => event.id), ['a', 'b']);
  assert.deepEqual(lanes.byDay.get(2).map((event) => event.id), ['c']);
});

test('after midnight in Moscow an event belongs to the next day, though UTC is still the previous one', () => {
  const lanes = eventLanes(['2026-10-20', '2026-10-21'], [
    { id: 'night', date: '2026-10-20T22:30:00+00:00', impact: 'risk' },
  ]);

  assert.deepEqual(lanes.risk, [1]);
});
