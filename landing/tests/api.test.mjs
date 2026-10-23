import test from 'node:test';
import assert from 'node:assert/strict';
import { createApi, ApiError } from '../src/lib/api.js';

const config = { apiBaseUrl: 'https://api.example', timeoutMs: 1000 };
const summary = { id: 's1', conversation_id: 'c1', title: 'Сводка', summary: 'Точный ответ бэкенда' };
const ok = value => ({ ok: true, json: async () => value });

test('summary request never sends client-entered company, role, period or prompt', async () => {
  let body;
  const api = createApi(config, { fetch: async (_url, opts) => { body = JSON.parse(opts.body); return ok(summary); } });
  await api.summary({ period: 'month', query: 'obsolete input', company_context: { industry: 'Торговля' }, user_context: { role: 'Директор' }, role: 'Директор' }, { requestId: 'summary-request' });
  assert.deepEqual(body, { request_id: 'summary-request' });
  assert.equal(Object.hasOwn(body, 'query'), false);
  assert.equal(Object.hasOwn(body, 'period'), false);
});

test('summary request uses bank session auth so the backend resolves user and company', async () => {
  let captured;
  const api = createApi(config, { fetch: async (url, opts) => { captured = { url, ...opts }; return ok(summary); }, contextProvider: () => ({ accessToken: 'test-only-token' }) });
  const result = await api.summary({}, { requestId: 'req1' });
  assert.equal(captured.url, 'https://api.example/api/v1/summaries');
  assert.equal(captured.method, 'POST');
  assert.equal(captured.credentials, 'same-origin');
  assert.equal(captured.headers.Authorization, 'Bearer test-only-token');
  assert.equal(captured.headers['Idempotency-Key'], 'req1');
  assert.deepEqual(JSON.parse(captured.body), { request_id: 'req1' });
  assert.equal(result.summary, summary.summary);
});

test('question is sent with summary and conversation IDs, not a client-generated answer', async () => {
  let captured;
  const api = createApi(config, { fetch: async (url, opts) => { captured = { url, ...opts }; return ok({ id: 'm', conversation_id: 'c1', answer: 'Готовый ответ' }); } });
  const result = await api.question({ summaryId: 's/1', conversationId: 'c1', message: 'Уточнение' }, { requestId: 'r2' });
  assert.equal(captured.url, 'https://api.example/api/v1/summaries/s%2F1/messages');
  assert.deepEqual(JSON.parse(captured.body), { conversation_id: 'c1', message: 'Уточнение', request_id: 'r2' });
  assert.equal(captured.headers.Authorization, undefined);
  assert.equal(result.answer, 'Готовый ответ');
});

test('wrong conversation response is rejected to prevent mixing reports', async () => {
  const api = createApi(config, { fetch: async () => ok({ id: 'm', conversation_id: 'other', answer: 'Ответ' }) });
  await assert.rejects(() => api.question({ summaryId: 's1', conversationId: 'c1', message: 'Вопрос' }), /другому диалогу/);
});

test('network failure is surfaced without automatic retries or sensitive details', async () => {
  let count = 0;
  const api = createApi(config, { fetch: async () => { count++; throw new TypeError('secret connection detail'); } });
  await assert.rejects(() => api.summary(), error => error instanceof ApiError && !error.message.includes('secret'));
  assert.equal(count, 1);
});

test('backend errors have useful user-facing messages without exposing raw payloads', async () => {
  for (const status of [401, 403, 404, 429, 500]) {
    const api = createApi(config, { fetch: async () => ({ ok: false, status }) });
    await assert.rejects(() => api.summary(), error => error instanceof ApiError && error.status === status && !!error.message);
  }
});

test('timeout aborts in-flight request and offers retry', async () => {
  let aborted = false;
  const api = createApi({ ...config, timeoutMs: 5 }, { fetch: async (_url, opts) => new Promise((_resolve, reject) => opts.signal.addEventListener('abort', () => { aborted = true; reject(new DOMException('Aborted', 'AbortError')); })) });
  await assert.rejects(() => api.summary(), /больше времени/);
  assert.equal(aborted, true);
});

test('caller cancellation is preserved as AbortError', async () => {
  const api = createApi(config, { fetch: async (_url, opts) => new Promise((_resolve, reject) => opts.signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))) });
  const controller = new AbortController();
  const request = api.summary({}, { signal: controller.signal });
  controller.abort();
  await assert.rejects(() => request, error => error.name === 'AbortError');
});

test('invalid backend JSON is a displayable error', async () => {
  const api = createApi(config, { fetch: async () => ({ ok: true, json: async () => { throw new SyntaxError('private payload'); } }) });
  await assert.rejects(() => api.summary(), /прочитать ответ/);
});

test('unsafe API origins and paths are rejected before fetch', async () => {
  for (const apiBaseUrl of ['http://production.example', 'javascript:alert(1)', 'https://user:password@api.example', 'https://api.example?token=secret']) assert.throws(() => createApi({ apiBaseUrl }));
  let fetched = false;
  const api = createApi({ ...config, summaryPath: '//attacker.example/api' }, { fetch: async () => { fetched = true; return ok(summary); } });
  await assert.rejects(() => api.summary(), /путь API/);
  assert.equal(fetched, false);
  assert.doesNotThrow(() => createApi({ apiBaseUrl: 'http://127.0.0.1:8000' }));
});

test('context provider can refresh short-lived auth without persisting it', async () => {
  const tokens = [];
  const api = createApi(config, { contextProvider: () => ({ accessToken: 'old' }), fetch: async (_url, opts) => { tokens.push(opts.headers.Authorization); return ok(summary); } });
  await api.summary();
  api.setContextProvider(() => ({ accessToken: 'new' }));
  await api.summary();
  assert.deepEqual(tokens, ['Bearer old', 'Bearer new']);
});
