import test from 'node:test';
import assert from 'node:assert/strict';
import { createSessionGuard } from '../src/session-state.js';

test('a previous account history cannot overwrite the new account history', () => {
  const guard = createSessionGuard();
  const oldHistory = guard.ticket();
  guard.reset();
  const newHistory = guard.ticket();
  assert.equal(oldHistory(), false);
  assert.equal(newHistory(), true);
});

test('logout and a newer request both invalidate pending history', () => {
  const guard = createSessionGuard();
  const first = guard.ticket();
  const second = guard.ticket();
  assert.equal(first(), false);
  assert.equal(second(), true);
  guard.reset();
  assert.equal(second(), false);
});
