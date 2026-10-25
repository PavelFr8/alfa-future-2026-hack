// Сводка в Markdown — для кнопок «Копировать» и «Скачать».

import { formatDateTime, formatDay } from './format.js';

const IMPACT = { risk: 'риск', opportunity: 'возможность', neutral: 'фон' };

export function toMarkdown(result, messages = []) {
  if (result.expert_analysis?.final_report?.markdown) {
    const offers = (result.offers || []).map(o => `- **${o.title}.** ${o.text} ${o.reason}${o.url ? ` ${o.url}` : ''}`).join('\n');
    const dialogue = messages.map(m => `**${m.author === 'user' ? 'Вопрос' : 'Ответ'}:** ${m.text}`).join('\n\n');
    const sections = [result.expert_analysis.final_report.markdown.trimEnd()];
    if (offers) sections.push(`## Продукты Альфа-Банка (реклама)\n\n${offers}`);
    if (dialogue) sections.push(`## Вопросы и ответы\n\n${dialogue}`);
    return `${sections.join('\n\n')}\n`;
  }
  const numbers = new Map(result.sources.map((source, index) => [source.id, index + 1]));
  const events = new Map(result.events.map((event) => [event.id, event]));
  const cite = (articleIds) => articleIds.map((id) => numbers.get(id)).filter(Boolean).map((n) => `[${n}]`).join('');
  const citeEvents = (eventIds) => cite(eventIds.map((id) => events.get(id)?.article_ids[0]).filter(Boolean));

  const lines = [`# ${result.title}`, ''];
  lines.push(`${formatDateTime(result.generated_at)} · ${result.company.title} · для роли «${result.audience.title}»`, '');
  if (result.overview) lines.push(result.overview, '');
  if (result.highlights.length) {
    lines.push('## Главное', '');
    for (const item of result.highlights) lines.push(`- ${item.text} (${IMPACT[item.impact]}) ${citeEvents(item.event_ids)}`);
    lines.push('');
  }
  for (const [title, items] of [['Риски', result.risks], ['Возможности', result.opportunities]]) {
    if (!items.length) continue;
    lines.push(`## ${title}`, '');
    for (const item of items) {
      lines.push(`### ${item.title}`, '', `${item.description} ${citeEvents(item.event_ids)}`, '');
      if (item.action) lines.push(`Что сделать: ${item.action}`, '');
    }
  }
  if (result.actions.length) {
    lines.push('## Что сделать', '');
    result.actions.forEach((action, index) => lines.push(`${index + 1}. ${action.title}`));
    lines.push('');
  }
  lines.push('## Ключевые события', '');
  for (const event of result.events) {
    lines.push(`- **${formatDay(event.date)}.** ${event.title} ${cite(event.article_ids)}`);
    if (event.why_it_matters) lines.push(`  Почему важно: ${event.why_it_matters}`);
  }
  lines.push('', '## Источники', '');
  result.sources.forEach((source, index) => lines.push(`${index + 1}. ${source.title} — ${source.publisher}, ${formatDay(source.published_at)}. ${source.url}`));
  if (messages.length) {
    lines.push('', '## Вопросы и ответы', '');
    for (const message of messages) lines.push(`**${message.author === 'user' ? 'Вопрос' : 'Ответ'}:** ${message.text}`, '');
  }
  return `${lines.join('\n').trim()}\n`;
}
