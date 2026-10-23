import test from 'node:test';
import assert from 'node:assert/strict';
import { escapeHTML, renderText, safeUrl, validateInput, parseSummary, parseAnswer, toMarkdown } from '../src/lib/model.js';

const minimal = () => ({ id: 's-1', conversation_id: 'c-1', title: 'Сводка', summary: 'Готовый текст бэкенда' });

test('backend text cannot inject executable HTML', () => {
  const value = '<img src=x onerror="alert(1)"> & \'text\'';
  assert.equal(escapeHTML(value), '&lt;img src=x onerror=&quot;alert(1)&quot;&gt; &amp; &#39;text&#39;');
  assert.equal(renderText(value).includes('<img'), false);
  assert.equal(renderText('- <script>bad()</script>\n- Второй пункт').includes('<script>'), false);
});

test('plain-text layout preserves paragraphs and bullet lists without generating content', () => {
  assert.equal(renderText('Абзац\nСтрока\n\n- Один\n- Два'), '<p>Абзац<br>Строка</p><ul><li>Один</li><li>Два</li></ul>');
});

test('source URLs reject javascript, data and relative links', () => {
  for (const value of ['javascript:alert(1)', 'data:text/html,test', '/relative', 'not a url']) assert.equal(safeUrl(value), null);
  assert.equal(safeUrl('https://example.com/report'), 'https://example.com/report');
});

test('input is nonempty, trimmed and bounded', () => {
  assert.equal(validateInput('  Вопрос  '), 'Вопрос');
  for (const value of ['', '  ', null, 42]) assert.throws(() => validateInput(value));
  assert.throws(() => validateInput('12345', 4));
  assert.equal(validateInput('1234', 4), '1234');
});

test('minimal backend summary needs no invented sections or sources', () => {
  const report = parseSummary(minimal());
  assert.deepEqual(report.sections, []);
  assert.deepEqual(report.sources, []);
  assert.deepEqual(report.suggested_questions, []);
  assert.equal(report.generated_at, null);
  assert.equal(report.summary, minimal().summary);
});

test('summary adapter preserves backend wording and ordering', () => {
  const raw = { ...minimal(), sections: [{ title: 'Название от бэкенда', content: 'Точный текст' }, { title: 'Второй', content: '' }], generated_at: '2026-10-21T09:00:00Z' };
  const result = parseSummary(raw);
  assert.deepEqual(result.sections, raw.sections);
  assert.equal(result.generated_at, raw.generated_at);
});

test('malformed summaries and optional arrays are rejected', () => {
  for (const raw of [null, {}, { ...minimal(), id: '' }, { ...minimal(), sections: 'text' }, { ...minimal(), sections: [null] }, { ...minimal(), sources: [{ title: 'Источник' }] }, { ...minimal(), suggested_questions: [42] }]) {
    assert.throws(() => parseSummary(raw));
  }
});

test('unsafe source stays as a non-clickable title and invalid timestamp is omitted', () => {
  const report = parseSummary({ ...minimal(), generated_at: 'bad-date', sources: [{ title: 'Документ', url: 'javascript:alert(1)' }] });
  assert.equal(report.sources[0].title, 'Документ');
  assert.equal(report.sources[0].url, null);
  assert.equal(report.generated_at, null);
});

test('backend answer requires conversation ID and does not rewrite text', () => {
  const value = { id: 'm', conversation_id: 'c', answer: 'Ответ\n\nот бэкенда' };
  assert.deepEqual(parseAnswer(value), value);
  assert.throws(() => parseAnswer({ answer: 'test' }));
});

test('export includes backend content and optional follow-up conversation', () => {
  const md = toMarkdown(parseSummary(minimal()), [{ role: 'user', text: 'Вопрос' }, { role: 'assistant', text: 'Ответ' }]);
  for (const value of ['# Сводка', 'Готовый текст бэкенда', '### Вопрос', '### Ответ']) assert.ok(md.includes(value));
  assert.equal(md.includes('## Источники'), false);
  assert.equal(md.includes('Период'), false);
  assert.equal(md.includes('Параметры сводки'), false);
});

test('export shows news summary, risks and opportunities received from backend', () => {
  const report = parseSummary({ ...minimal(), sections: [{ title: 'Возможные риски', content: 'Риск от бэкенда' }, { title: 'Возможности', content: 'Возможность от бэкенда' }] });
  const md = toMarkdown(report);
  for (const value of ['## Сводка новостей', '## Возможные риски', '## Возможности', 'Риск от бэкенда', 'Возможность от бэкенда']) assert.ok(md.includes(value));
  assert.equal(md.includes('undefined'), false);
});
