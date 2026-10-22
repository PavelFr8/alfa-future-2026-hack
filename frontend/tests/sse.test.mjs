import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createSseParser } from '../src/sse.js';

function parse(...chunks) {
  const events = [];
  const parser = createSseParser((event) => events.push(event));
  chunks.forEach((chunk) => parser.push(chunk));
  return events;
}

test('event split across chunks arrives whole', () => {
  const events = parse('id: 3\nevent: st', 'ep\ndata: {"id": "news", "status"', ': "running"}\n', '\n');

  assert.deepEqual(events, [{ type: 'step', id: 3, data: { id: 'news', status: 'running' } }]);
});

test('comments keep the connection alive and are not events', () => {
  const events = parse(': ping\n\n', 'event: result\ndata: {"ok": true}\n\n');

  assert.deepEqual(events.map((event) => event.type), ['result']);
});

test('several data lines are joined with a newline', () => {
  const [event] = parse('data: first\ndata: second\n\n');

  assert.equal(event.data, 'first\nsecond');
  assert.equal(event.type, 'message');
});

test('windows line endings are understood', () => {
  const [event] = parse('event: error\r\ndata: {"message": "x"}\r\n\r\n');

  assert.deepEqual(event, { type: 'error', id: null, data: { message: 'x' } });
});
