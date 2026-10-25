import assert from 'node:assert/strict';
import { test } from 'node:test';

import { toMarkdown } from '../src/export.js';

test('expert summary export keeps advertising labelled and separate from the analysis', () => {
  const result = {
    expert_analysis: { final_report: { markdown: '# Отчёт\n' } },
    offers: [{ title: 'Факторинг', text: 'Деньги за отгрузку сразу.', reason: 'Вывод о ставках.', url: '' }],
  };

  const text = toMarkdown(result, [{ author: 'user', text: 'Что с рублём?' }]);

  assert.equal(text, [
    '# Отчёт',
    '## Продукты Альфа-Банка (реклама)',
    '- **Факторинг.** Деньги за отгрузку сразу. Вывод о ставках.',
    '## Вопросы и ответы',
    '**Вопрос:** Что с рублём?',
  ].join('\n\n') + '\n');
});
