import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  count,
  formatClock,
  formatDuration,
  formatRelativeDay,
  formatRubles,
  formatShare,
  formatWeekdayDay,
  greeting,
  inOutlets,
  initials,
} from '../src/format.js';

test('numbers agree with words', () => {
  assert.equal(count(1, 'статья', 'статьи', 'статей'), '1 статья');
  assert.equal(count(4, 'статья', 'статьи', 'статей'), '4 статьи');
  assert.equal(count(12, 'статья', 'статьи', 'статей'), '12 статей');
  assert.equal(count(164, 'статья', 'статьи', 'статей'), '164 статьи');
  assert.equal(inOutlets(21), 'в 21 издании');
  assert.equal(inOutlets(34), 'в 34 изданиях');
});

test('revenue and shares read like a person would say them', () => {
  assert.equal(formatRubles(39_800_000_000), '39,8 млрд ₽');
  assert.equal(formatRubles(760_400_000), '760,4 млн ₽');
  assert.equal(formatRubles(15_000_000_000), '15 млрд ₽');
  assert.equal(formatShare(0.1747), '17%');
  assert.equal(formatShare(0.003), 'меньше 1%');
});

test('durations read like a person would say them', () => {
  assert.equal(formatDuration(420), '0,4 с');
  assert.equal(formatDuration(12_400), '12 с');
  assert.equal(formatDuration(65_000), '1 мин 05 с');
  assert.equal(formatClock(7_900), '0:07');
  assert.equal(formatClock(102_000), '1:42');
});

test('days are counted in Moscow time', () => {
  const now = new Date('2026-10-22T10:00:00Z');

  assert.equal(formatRelativeDay('2026-10-22T05:00:00Z', now), 'Сегодня');
  // 21:30 UTC — это уже 00:30 следующего дня по Москве.
  assert.equal(formatRelativeDay('2026-10-21T21:30:00Z', now), 'Сегодня');
  assert.equal(formatRelativeDay('2026-10-21T20:30:00Z', now), 'Вчера');
  assert.equal(formatRelativeDay('2026-10-21T10:00:00Z', now), 'Вчера');
  assert.equal(formatRelativeDay('2026-10-19T10:00:00Z', now), '19 октября');
});

test('greeting and initials', () => {
  assert.equal(greeting(new Date('2026-10-22T06:00:00Z')), 'Доброе утро');
  assert.equal(greeting(new Date('2026-10-22T12:00:00Z')), 'Добрый день');
  assert.equal(initials('Анна Белова'), 'АБ');
});

test('chart days carry the weekday: weekend dips explain themselves', () => {
  assert.equal(formatWeekdayDay('2026-10-23'), 'пятница, 23 октября');
  assert.equal(formatWeekdayDay('2026-10-25'), 'воскресенье, 25 октября');
});
