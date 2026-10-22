import { parseSummary, parseAnswer } from './model.js';

// Static fixtures for interface review. No network, inference, news collection or analytics.
// Every demo request gets the same example, regardless of the user's request.
const fixture = {
  id: 'demo-summary', conversation_id: 'demo-conversation',
  title: 'Новости и влияние на компанию',
  generated_at: '2026-10-21T09:00:00Z',
  summary: 'Демонстрационный сценарий, события вымышлены. Поставщик увеличил срок доставки. При этом на рынке появились предложения от других поставщиков.',
  sections: [
    { title: 'Возможные риски', content: '- Увеличение срока доставки может привести к нехватке товара.\n- Задержка поставок может повлиять на выполнение заказов.' },
    { title: 'Возможности', content: '- Другие поставщики могут снизить зависимость от одного контрагента.\n- Новые предложения позволяют сравнить условия закупки.' }
  ],
  sources: [],
  suggested_questions: ['Какой риск важнее для моей компании?', 'Как можно использовать эти возможности?', 'На каких новостях основаны выводы?']
};

function pause(signal, ms) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Отменено', 'AbortError'));
    const timer = setTimeout(() => { signal?.removeEventListener('abort', abort); resolve(); }, ms);
    function abort() { clearTimeout(timer); reject(new DOMException('Отменено', 'AbortError')); }
    signal?.addEventListener('abort', abort, { once: true });
  });
}

export const demoApi = {
  async summary(_payload, { signal } = {}) { await pause(signal, 1400); return parseSummary(fixture); },
  async question(_payload, { signal } = {}) {
    await pause(signal, 1000);
    return parseAnswer({
      id: crypto.randomUUID(), conversation_id: 'demo-conversation',
      answer: 'Это пример ответа. Чтобы получить ответ на ваш вопрос, нужно подключить сервис.'
    });
  }
};
