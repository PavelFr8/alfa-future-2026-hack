import assert from 'node:assert/strict';
import { test } from 'node:test';

import { applyEvent, createChain, fromSnapshot, stepElapsed } from '../src/chain-state.js';

const plan = [
  { id: 'profile', title: 'Профиль компании' },
  { id: 'news', title: 'Новости' },
  { id: 'check', title: 'Проверка источников' },
];

function play(...events) {
  return events.reduce((chain, [event, now]) => applyEvent(chain, event, now), createChain());
}

const started = { type: 'started', data: { run_id: 'run_1', plan } };
const step = (data) => ({ type: 'step', data });

test('plan shows every step as pending before work starts', () => {
  const chain = play([started, 0]);

  assert.equal(chain.status, 'running');
  assert.equal(chain.runId, 'run_1');
  assert.deepEqual(chain.steps.map((item) => [item.id, item.status]), [
    ['profile', 'pending'], ['news', 'pending'], ['check', 'pending'],
  ]);
});

test('step updates replace the same row instead of adding new ones', () => {
  const chain = play(
    [started, 0],
    [step({ id: 'news', status: 'running', title: 'Ищу новости', progress: { done: 1, total: 9, unit: 'тем' } }), 100],
    [step({ id: 'news', status: 'running', title: 'Ищу новости', progress: { done: 5, total: 9, unit: 'тем' } }), 900],
    [step({ id: 'news', status: 'done', title: 'Найдено 164 статьи', duration_ms: 1500 }), 1600],
  );

  const news = chain.steps.find((item) => item.id === 'news');
  assert.equal(chain.steps.length, 3);
  assert.equal(news.status, 'done');
  assert.equal(news.title, 'Найдено 164 статьи');
  assert.equal(news.startedAt, 100);
  assert.equal(stepElapsed(news), 1500);
});

test('step that was not planned goes before the first pending step', () => {
  const chain = play(
    [started, 0],
    [step({ id: 'profile', status: 'done', title: 'Профиль изучен' }), 10],
    [step({ id: 'search', status: 'running', title: 'Ищу свежие новости' }), 20],
  );

  assert.deepEqual(chain.steps.map((item) => item.id), ['profile', 'search', 'news', 'check']);
});

test('result drops steps that never ran', () => {
  const chain = play(
    [started, 0],
    [step({ id: 'profile', status: 'done', title: 'Профиль изучен' }), 10],
    [{ type: 'result', data: {} }, 20],
  );

  assert.equal(chain.status, 'done');
  assert.deepEqual(chain.steps.map((item) => item.id), ['profile']);
});

test('error marks the running step and keeps the message', () => {
  const chain = play(
    [started, 0],
    [step({ id: 'news', status: 'running', title: 'Ищу новости' }), 10],
    [{ type: 'error', data: { message: 'Не нашлось новостей' } }, 20],
  );

  assert.equal(chain.status, 'error');
  assert.equal(chain.error, 'Не нашлось новостей');
  assert.equal(chain.steps.find((item) => item.id === 'news').status, 'error');
});

test('failed run from history does not keep a spinning step', () => {
  const chain = fromSnapshot({
    run_id: 'run_2',
    status: 'failed',
    duration_ms: null,
    error: 'Подготовка прервалась',
    steps: [{ id: 'news', status: 'running', title: 'Ищу новости' }],
  });

  assert.equal(chain.status, 'error');
  assert.equal(chain.error, 'Подготовка прервалась');
  assert.equal(chain.steps[0].status, 'error');
});

test('snapshot from history becomes a finished chain', () => {
  const chain = fromSnapshot({
    run_id: 'run_1',
    status: 'done',
    duration_ms: 41000,
    steps: [{ id: 'news', status: 'done', title: 'Найдено 164 статьи', duration_ms: 8000 }],
  });

  assert.equal(chain.status, 'done');
  assert.equal(chain.durationMs, 41000);
  assert.equal(chain.steps[0].planTitle, 'Найдено 164 статьи');
});
