export const MAX_QUESTION = 4000;

export function escapeHTML(value = '') {
  return String(value).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

export function safeUrl(value) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

export function validateInput(value, max = MAX_QUESTION) {
  if (typeof value !== 'string' || !value.trim()) throw new Error('Напишите уточняющий вопрос.');
  if (value.trim().length > max) throw new Error(`Можно отправить не более ${max} символов.`);
  return value.trim();
}

const nonempty = value => typeof value === 'string' && value.trim().length > 0;

export function parseSummary(data) {
  if (!data || !nonempty(data.id) || !nonempty(data.conversation_id) || !nonempty(data.title) || !nonempty(data.summary)) {
    throw new Error('Сервис вернул сводку в неизвестном формате. Попробуйте ещё раз.');
  }
  if (data.sections != null && (!Array.isArray(data.sections) || data.sections.some(s => !s || !nonempty(s.title) || typeof s.content !== 'string'))) {
    throw new Error('Не удалось прочитать разделы сводки.');
  }
  if (data.sources != null && (!Array.isArray(data.sources) || data.sources.some(s => !s || !nonempty(s.title) || typeof s.url !== 'string'))) {
    throw new Error('Не удалось прочитать источники сводки.');
  }
  if (data.suggested_questions != null && (!Array.isArray(data.suggested_questions) || data.suggested_questions.some(q => !nonempty(q)))) {
    throw new Error('Не удалось прочитать варианты уточняющих вопросов.');
  }
  return {
    id: data.id,
    conversation_id: data.conversation_id,
    title: data.title,
    summary: data.summary,
    generated_at: typeof data.generated_at === 'string' && Number.isFinite(Date.parse(data.generated_at)) ? data.generated_at : null,
    sections: (data.sections ?? []).map(s => ({ title: s.title, content: s.content })),
    sources: (data.sources ?? []).map(s => ({ title: s.title, url: safeUrl(s.url), publisher: typeof s.publisher === 'string' ? s.publisher : '' })),
    suggested_questions: (data.suggested_questions ?? []).slice(0, 4)
  };
}

export function parseAnswer(data) {
  if (!data || !nonempty(data.id) || !nonempty(data.conversation_id) || !nonempty(data.answer)) {
    throw new Error('Сервис вернул ответ в неизвестном формате. Попробуйте ещё раз.');
  }
  return { id: data.id, conversation_id: data.conversation_id, answer: data.answer };
}

export function formatDate(value) {
  if (!value) return '';
  return new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Moscow' }).format(new Date(value));
}

// Safe plain-text presentation: the backend owns the content; HTML is never executed.
export function renderText(value) {
  return String(value).split(/\n\s*\n/).filter(Boolean).map(paragraph => {
    const lines = paragraph.split('\n');
    if (lines.every(line => /^[-•]\s/.test(line))) {
      return `<ul>${lines.map(line => `<li>${escapeHTML(line.replace(/^[-•]\s/, ''))}</li>`).join('')}</ul>`;
    }
    return `<p>${escapeHTML(paragraph).replaceAll('\n', '<br>')}</p>`;
  }).join('');
}

export function toMarkdown(report, messages = []) {
  const lines = [`# ${report.title}`, ''];
  if (report.generated_at) lines.push(`Сформировано: ${formatDate(report.generated_at)} МСК`, '');
  lines.push('## Сводка новостей', '', report.summary, '');
  for (const section of report.sections) lines.push(`## ${section.title}`, '', section.content, '');
  if (report.sources.length) {
    lines.push('## Источники', '');
    for (const source of report.sources) lines.push(source.url ? `- ${source.title} — ${source.url}` : `- ${source.title}`);
  }
  if (messages.length) {
    lines.push('', '## Уточнения', '');
    for (const message of messages) lines.push(`### ${message.role === 'user' ? 'Вопрос' : 'Ответ'}`, '', message.text, '');
  }
  return lines.join('\n');
}
