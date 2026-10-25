import test from 'node:test';
import assert from 'node:assert/strict';
import { partialAnalysisMessage } from '../src/expert-status.js';

test('strategy failure is not presented as missing news analysis', () => {
  const message = partialAnalysisMessage({ coverage: {
    personal_opinions: 20, uninterpreted_fact_ids: [], failed_stages: ['strategy_reviewer'],
  }});
  assert.match(message, /ревью стратегии/);
  assert.doesNotMatch(message, /Фактов без/);
});

test('shows actual number of uninterpreted facts', () => {
  assert.match(partialAnalysisMessage({ coverage: {
    personal_opinions: 3, uninterpreted_fact_ids: ['F1', 'F2'], failed_stages: [],
  }}), /разбора: 2/);
});
