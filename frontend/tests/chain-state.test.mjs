import assert from 'node:assert/strict';
import { test } from 'node:test';

import { applyEvent, chainElapsed, createChain, foldedSteps, fromSnapshot, stepElapsed } from '../src/chain-state.js';

function play(...events) {
  return events.reduce((chain, [event, now]) => applyEvent(chain, event, now), createChain());
}

const started = { type: 'started', data: { run_id: 'run_1' } };
const step = (data) => ({ type: 'step', data });

test('chain starts empty: no steps until the agent takes one up', () => {
  const chain = play([started, 0]);

  assert.equal(chain.status, 'running');
  assert.equal(chain.runId, 'run_1');
  assert.deepEqual(chain.steps, []);
});

test('step updates replace the same row instead of adding new ones', () => {
  const chain = play(
    [started, 0],
    [step({ id: 'news', status: 'running', title: 'Ищу новости', progress: { done: 1, total: 9, unit: 'тем' } }), 100],
    [step({ id: 'news', status: 'running', title: 'Ищу новости', progress: { done: 5, total: 9, unit: 'тем' } }), 900],
    [step({ id: 'news', status: 'done', title: 'Найдено 164 статьи', duration_ms: 1500 }), 1600],
  );

  const news = chain.steps.find((item) => item.id === 'news');
  assert.equal(chain.steps.length, 1);
  assert.equal(news.status, 'done');
  assert.equal(news.title, 'Найдено 164 статьи');
  assert.equal(news.startedAt, 100);
  assert.equal(stepElapsed(news), 1500);
});

test('steps line up in the order the agent takes them up', () => {
  const chain = play(
    [started, 0],
    [step({ id: 'profile', status: 'running', title: 'Изучаю профиль' }), 10],
    [step({ id: 'search', status: 'running', title: 'Ищу свежие новости' }), 20],
    [step({ id: 'profile', status: 'done', title: 'Профиль изучен' }), 30],
    [step({ id: 'search', status: 'done', title: 'Найдено 12 статей' }), 40],
    [step({ id: 'search-2', status: 'running', title: 'Ищу ещё' }), 50],
  );

  assert.deepEqual(chain.steps.map((item) => item.id), ['profile', 'search', 'search-2']);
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
  assert.equal(chain.steps[0].title, 'Найдено 164 статьи');
});

test('replaying events after refresh keeps server start and finish times', () => {
  const start = Date.parse('2026-10-24T10:00:00Z');
  const chain = play(
    [{type: 'started', data: {run_id: 'run_1', started_at: '2026-10-24T10:00:00Z', emitted_at: '2026-10-24T10:00:00Z'}}, start + 120000],
    [{type: 'step', data: {id: 'expert', status: 'running', emitted_at: '2026-10-24T10:00:05Z'}}, start + 120100],
    [{type: 'result', data: {emitted_at: '2026-10-24T10:01:30Z'}}, start + 121000],
  );
  assert.equal(chain.startedAt, start);
  assert.equal(chain.finishedAt - chain.startedAt, 90000);
  assert.equal(chain.steps[0].startedAt, start + 5000);
});

test('running snapshot continues elapsed time instead of restarting at zero', () => {
  const start = Date.parse('2026-10-24T10:00:00Z');
  const chain = fromSnapshot({run_id: 'run_1', status: 'running', started_at: '2026-10-24T10:00:00Z', finished_at: null, duration_ms: null, steps: []});
  assert.equal(chain.startedAt, start);
  assert.equal(chain.durationMs, null);
  assert.equal(chainElapsed(chain, start + 75000), 75000);
});

test('while the agent works only the latest steps stay in view, earlier ones fold away', () => {
  const ids = ['profile', 'topics', 'news', 'events', 'reading', 'plan'];
  const chain = play([started, 0], ...ids.map((id, index) => [step({ id, status: index < 5 ? 'done' : 'running', title: id }), index]));

  assert.equal(foldedSteps(chain, 4), 2);
  assert.equal(foldedSteps(play([started, 0], [step({ id: 'news', status: 'running', title: 'Ищу' }), 1]), 4), 0);
});

test('finished chain is never folded: "how it was prepared" shows every step', () => {
  const chain = fromSnapshot({ status: 'done', run_id: 'run_1', steps: Array.from({ length: 9 }, (_, i) => ({ id: `s${i}`, status: 'done', title: '' })) });

  assert.equal(foldedSteps(chain, 4), 0);
});
