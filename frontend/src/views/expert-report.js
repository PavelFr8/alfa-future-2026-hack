// Verified text is presented directly: no summarisation or rewriting at render time.
import { partialAnalysisMessage, uncoveredNewsFacts } from '../expert-status.js';
import { h, safeUrl } from '../dom.js';

const LABELS = { risk: 'Риск для компании', opportunity: 'Возможность для компании', neutral: 'Контекст для компании' };

function jumpTo(id) {
  return event => {
    event.preventDefault();
    document.getElementById(id)?.scrollIntoView({ block: 'start' });
  };
}

function sourceLink(source, label) {
  const documentUrl = source?.source_type === 'bank_analytics' && source?.provenance?.original_file
    ? `/api/v1/bank-materials/${source.source_id}/#page=${source.page || 1}` : null;
  const url = safeUrl(documentUrl || source?.url || source?.source_link);
  return url ? h('a', { href: url, target: '_blank', rel: 'noopener noreferrer' }, label || source.title) : null;
}

function field(title, text, className = '') {
  return h('div', { class: `expert-field ${className}` }, h('h4', {}, title), h('p', {}, text));
}

function bankAnalysis(report, cards, sources) {
  const citations = new Map();
  for (const card of cards) {
    for (const evidence of card.grounding.draft.bank_evidence || []) {
      const key = `${evidence.source_id}\n${evidence.quote}`;
      if (!citations.has(key)) citations.set(key, evidence);
    }
  }
  return h('section', { class: 'expert-bank', id: 'alfa-bank-analysis', 'aria-labelledby': 'alfa-bank-title' },
    h('div', { class: 'expert-bank__heading' }, h('span', { class: 'expert-bank__mark', 'aria-hidden': 'true' }, 'А'),
      h('div', {}, h('p', { class: 'expert-eyebrow' }, 'Экспертиза банка'), h('h2', { id: 'alfa-bank-title' }, 'Аналитика Альфа-Банка'))),
    citations.size ? [...citations.values()].map(evidence => {
      const source = sources.get(evidence.source_id);
      return h('div', { class: 'expert-bank__material' },
        h('p', { class: 'expert-bank__meta' }, [source?.title, source?.date_label || source?.published_at?.slice(0, 10), source?.page ? `Страница ${source.page}` : null].filter(Boolean).join(' · ')),
        h('blockquote', {}, evidence.quote), sourceLink(source, 'Открыть материал банка'));
    }) : h('p', {}, 'В этом разборе нет подтверждённой цитаты банка, применимой к выбранным событиям.'),
    h('p', { class: 'expert-bank__scope' }, 'Выше — цитаты из датированных материалов банка. Персональные выводы ниже сформированы ИИ-аналитиком и не являются индивидуальной оценкой компании Альфа-Банком.'));
}

// Нативная реклама: продукт к выводу подбирает код по каталогу, а не модель. Блок отделён
// от выводов ИИ и от аналитики банка и подписан как реклама.
function offerBlock(offer) {
  const url = safeUrl(offer.url);
  return h('aside', { class: 'expert-offer', 'aria-label': `Реклама: ${offer.title}` },
    h('p', { class: 'expert-offer__label' }, 'Реклама · АО «Альфа-Банк»'),
    h('h4', {}, offer.title),
    h('p', {}, offer.text),
    h('p', { class: 'expert-offer__reason' }, offer.reason),
    url
      ? h('a', { class: 'expert-offer__link', href: url, target: '_blank', rel: 'noopener noreferrer sponsored' }, 'Подробнее на сайте банка')
      : h('p', { class: 'expert-offer__reason' }, 'Условия расскажет ваш менеджер.'));
}

function opinion(card, report, sections, sources, strategy, offer) {
  const draft = card.grounding.draft;
  const facts = report.facts.filter(f => card.fact_ids.includes(f.id));
  const source = facts.flatMap(f => f.evidence).map(e => sources.get(e.source_id)).find(Boolean);
  const block = sections.find(s => s.id === `${strategy ? 'strategy' : 'expert'}-${card.id}`);
  return h('article', { class: `expert-opinion expert-opinion--${card.kind}`, id: `${strategy ? 'strategy' : 'expert'}-${card.id}` },
    h('div', { class: 'expert-opinion__meta' },
      h('span', { class: `expert-impact expert-impact--${card.kind}` }, LABELS[card.kind] || 'Вывод для компании'),
      h('span', {}, 'ИИ-аналитик')),
    h('h3', {}, strategy ? 'Стратегический вывод' : (source?.title || 'Вывод по профилю компании')),
    !strategy && facts.length ? h('details', { class: 'expert-detail' }, h('summary', {}, 'Что произошло'),
      ...facts.map(f => h('p', {}, f.statement))) : null,
    field(strategy ? 'Стратегический вывод для вашей компании' : 'Персональный вывод для вашей компании', draft.client_takeaway || draft.inference, 'expert-field--main'),
    draft.client_takeaway ? h('details', { class: 'expert-detail' }, h('summary', {}, 'Почему это важно: механизм и последствия'), h('p', {}, draft.inference)) : null,
    field('Что делать', draft.decision, 'expert-field--action'),
    field('Следующий шаг и критерий решения', draft.verification, 'expert-field--next'),
    offer ? offerBlock(offer) : null,
    h('details', { class: 'expert-detail' }, h('summary', {}, 'Когда вывод изменится'), h('p', {}, draft.alternative)),
    draft.bank_view ? h('div', { class: 'expert-bank-application' },
      h('p', { class: 'expert-eyebrow' }, 'АНАЛИТИКА АЛЬФА-БАНКА'),
      h('h4', {}, 'Что аналитика Альфа-Банка означает для вашей компании'),
      h('p', {}, draft.bank_view),
      h('p', { class: 'expert-bank-application__scope' }, 'Применение материалов банка к компании подготовлено ИИ-аналитиком.'),
      h('a', { href: '#alfa-bank-analysis', onClick: jumpTo('alfa-bank-analysis') }, 'Аналитика Альфа-Банка ↑')) : null,
    block?.table ? h('details', { class: 'expert-detail' }, h('summary', {}, 'На каких данных компании основан вывод'),
      h('table', {}, h('thead', {}, h('tr', {}, ...block.table.headers.map(t => h('th', {}, t)))),
        h('tbody', {}, ...block.table.rows.map(row => h('tr', {}, ...row.map(t => h('td', {}, t))))))) : null,
    h('div', { class: 'expert-opinion__sources' }, ...(block?.items || []).map(item => {
      const url = /^#expert-I[0-9]+$/.test(item.url || '') ? item.url : safeUrl(item.url);
      return url ? h('a', { href: url, ...(url.startsWith('#') ? { onClick: jumpTo(url.slice(1)) } : { target: '_blank', rel: 'noopener noreferrer' }) }, item.text) : h('span', {}, item.text);
    })));
}

export function renderExpertAnalysis(report, sections = [], offers = []) {
  const sources = new Map([...report.sources, ...report.bank_sources].map(s => [s.source_id, s]));
  const offerFor = new Map(offers.map(offer => [offer.card_id, offer]));
  const cards = [...report.expert_cards, ...report.strategy_cards];
  const uncovered = uncoveredNewsFacts(report);
  const excluded = (report.excluded_events || []).filter(e => e.attempts === 2);
  return h('section', { class: 'expert-report' },
    report.status === 'partial' ? h('div', { class: 'notice notice--warning', role: 'status' },
      h('p', {}, partialAnalysisMessage(report)),
      h('a', { href: '#/new' }, 'Повторить анализ')) : null,
    report.coverage ? h('p', { class: 'expert-coverage' },
      `Передано в разбор: ${report.coverage.selected_publications} публикаций. Подтверждено: ${report.coverage.verified_facts} фактов из ${report.coverage.supporting_publications} публикаций. Персональных разборов: ${report.coverage.personal_opinions}; стратегических выводов: ${report.coverage.strategic_insights}.`) : null,
    h('section', { class: 'expert-primary', 'aria-labelledby': 'expert-primary-title' },
      h('header', { class: 'expert-primary__header' },
        h('p', { class: 'expert-eyebrow' }, 'Главное для вашего бизнеса'),
        h('h2', { id: 'expert-primary-title' }, 'Основной отчёт'),
        h('p', {}, 'Начните здесь: ключевые выводы и решения для вашей компании.'),
        h('a', { class: 'expert-primary__jump', href: '#expert-personal-title', onClick: jumpTo('expert-personal-title') }, 'К персональным разборам новостей ↓')),
      h('div', { class: 'expert-primary__figures', 'aria-label': 'Проверенные результаты анализа' },
        ...[
          [report.facts.length, 'подтверждённых фактов'],
          [report.expert_cards.length, 'персональных разборов'],
          [report.strategy_cards.length, 'стратегических выводов'],
        ].map(([value, label]) => h('div', {}, h('strong', {}, String(value)), h('span', {}, label)))),
      h('div', { class: 'expert-section-title' }, h('h3', {}, 'Инсайты и возможности для компании'),
        h('p', {}, 'Приоритеты и следующие шаги на основе проверенных новостей и профиля бизнеса.')),
      ...report.strategy_cards.map(c => opinion(c, report, sections, sources, true, offerFor.get(c.id))),
      !report.strategy_cards.length ? h('p', {}, 'Подтверждённых стратегических выводов пока нет. Проверенные персональные разборы приведены ниже.') : null,
      bankAnalysis(report, cards, sources)),
    h('div', { class: 'expert-section-title', id: 'expert-personal-title' }, h('h2', {}, 'Персональные выводы по новостям'),
      h('p', {}, 'Что событие меняет именно для вашей компании и какой шаг стоит сделать.')),
    ...report.expert_cards.map(c => opinion(c, report, sections, sources, false, offerFor.get(c.id))),
    uncovered.length ? h('details', { class: 'expert-detail expert-uncovered' },
      h('summary', {}, 'Новости без подтверждённого персонального вывода'),
      h('p', {}, 'Интерпретации этих фактов не прошли проверку. Неподтверждённые рекомендации не показаны.'),
      ...uncovered.map(f => h('p', {}, f.statement))) : null,
    excluded.length ? h('details', { class: 'expert-detail expert-excluded' },
      h('summary', {}, `Исключены после повторной проверки: ${excluded.length}`),
      h('p', {}, 'Эти новости получили одну попытку доработки. После второго отказа они исключены из рекомендаций.'),
      ...excluded.map(event => h('div', {}, h('h3', {}, event.title),
        ...(event.reasons || []).map(reason => h('p', {}, reason))))) : null,
    h('details', { class: 'expert-detail' }, h('summary', {}, 'Основания и ограничения анализа'),
      ...sections.filter(s => s.id === 'limitations').flatMap(s => [...s.paragraphs, ...s.items]).map(p => h('p', {}, p.text))));
}
