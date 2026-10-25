import test from 'node:test';
import assert from 'node:assert/strict';
import { partialAnalysisMessage, uncoveredNewsFacts } from '../src/expert-status.js';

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

test('several publications of one event share coverage; other events stay uncovered', () => {
  const report = {
    sources: [
      { source_id: 'a', cluster_id: 'event-1' },
      { source_id: 'b', cluster_id: 'event-1' },
      { source_id: 'c', cluster_id: 'event-2' },
    ],
    facts: ['a', 'b', 'c'].map((id, i) => ({ id: `F${i + 1}`, evidence: [{ source_id: id }] })),
    expert_cards: [{ fact_ids: ['F1'] }], strategy_cards: [],
  };
  assert.deepEqual(uncoveredNewsFacts(report).map(f => f.id), ['F3']);
  report.excluded_events = [{ fact_ids: ['F3'], attempts: 1 }];
  assert.deepEqual(uncoveredNewsFacts(report).map(f => f.id), ['F3']);
  report.excluded_events[0].attempts = 2;
  assert.deepEqual(uncoveredNewsFacts(report), []);
});
