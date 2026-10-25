import assert from 'node:assert/strict';
import { getEventListeners } from 'node:events';
import test from 'node:test';
import { sleep } from '../src/dom.js';

test('completed waits release their abort listeners', async () => {
  const controller = new AbortController();
  for (let i = 0; i < 12; i += 1) await sleep(0, controller.signal);
  assert.equal(getEventListeners(controller.signal, 'abort').length, 0);
});

test('aborting a wait rejects with the cancellation reason and removes the listener', async () => {
  const controller = new AbortController();
  const reason = new Error('Cancelled');
  const pending = sleep(10_000, controller.signal);
  controller.abort(reason);
  await assert.rejects(pending, (error) => error === reason);
  assert.equal(getEventListeners(controller.signal, 'abort').length, 0);
  await assert.rejects(sleep(0, controller.signal), (error) => error === reason);
});
