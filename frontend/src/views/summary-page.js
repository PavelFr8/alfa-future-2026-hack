// Страница сводки: пока агент работает — цепочка шагов, потом — сводка и вопросы по ней.

import { api } from '../api.js';
import { createChainView } from '../chain-view.js';
import { h } from '../dom.js';
import { count, inOutlets } from '../format.js';
import { icon } from '../icons.js';
import { followRun } from '../run-stream.js';
import { createChat } from './chat.js';
import { renderReport, reportSkeleton } from './report.js';

export function renderSummaryPage(main, { summaryId, account, onCreated, onChanged }) {
  const controller = new AbortController();
  const page = h('div', { class: 'page summary-page' });
  main.replaceChildren(page);
  let chain = null;

  if (summaryId) open(summaryId);
  else generate();

  return () => {
    controller.abort();
    chain?.destroy();
  };

  function generate() {
    const requestId = crypto.randomUUID();
    let runId = null;
    showProgress(() => runId);
    follow(() => api.startSummary(requestId, controller.signal), (event) => {
      if (event.type !== 'started') return;
      runId = event.data.run_id;
      onCreated(event.data.summary_id);
    });
  }

  async function open(id) {
    page.replaceChildren(reportSkeleton());
    let detail;
    try {
      detail = await api.summary(id);
    } catch (error) {
      if (!controller.signal.aborted) page.replaceChildren(missing(error));
      return;
    }
    if (controller.signal.aborted) return;
    if (detail.result) {
      const finished = createChainView({ kind: 'summary', snapshot: detail.run });
      showReport(detail.result, finished, detail);
    } else if (detail.run?.status === 'running') {
      const runId = detail.run.run_id;
      showProgress(() => runId, detail.run);
      follow((after) => api.runEvents(runId, after, controller.signal));
    } else {
      chain = createChainView({ kind: 'summary', snapshot: detail.run ?? { status: 'failed', steps: [] } });
      page.replaceChildren(progressHeader(account, 'Сводка не готова'), chain.element, retryActions());
    }
  }

  function showProgress(currentRunId, snapshot = null) {
    chain = createChainView({
      kind: 'summary',
      snapshot,
      onStop: () => {
        const runId = currentRunId();
        if (runId) api.cancelRun(runId).catch(() => {});
      },
      onSettled: settled,
    });
    page.replaceChildren(progressHeader(account, account.company.title), chain.element, reportSkeleton());
    chain.element.querySelector('.chain__stop')?.focus({ preventScroll: true });
  }

  function follow(openStream, onEvent = () => {}) {
    followRun(openStream, {
      signal: controller.signal,
      onEvent(event) {
        onEvent(event);
        chain.setReconnecting(false);
        chain.push(event);
      },
      onReconnecting: () => chain.setReconnecting(true),
    }).catch((error) => {
      if (!controller.signal.aborted) chain.push({ type: 'error', data: { message: error.message } });
    });
  }

  function settled(event) {
    onChanged();
    if (event.type === 'result') {
      showReport(event.data, chain);
      setTimeout(() => chain.collapse(), 900);
    } else {
      page.querySelector('.report-skeleton')?.replaceWith(retryActions());
    }
  }

  // saved — что сервер уже знает о сводке: вопросы, ответ в работе и оценки клиента.
  function showReport(result, chainView, saved = {}) {
    const { messages = [], pending_run_id: pendingRunId = null, feedback = [] } = saved;
    chain = chainView;
    chain.setSummaryLine(`${count(result.stats.articles, 'статья', 'статьи', 'статей')} ${inOutlets(result.stats.outlets)}`);
    const chat = createChat({
      summaryId: result.id,
      suggested: result.suggested_questions,
      messages,
      pendingRunId,
      feedback,
      signal: controller.signal,
    });
    const report = renderReport(result, {
      chain: chain.element,
      getMessages: chat.messages,
      feedback: feedback.find((item) => item.message_id === null) ?? null,
    });
    const layout = h('div', { class: 'summary-layout', dataset: { tab: 'report' } },
      tabs((tab) => { layout.dataset.tab = tab; }, messages.length),
      h('div', { class: 'summary-layout__report' }, report),
      h('aside', { class: 'summary-layout__chat', 'aria-label': 'Вопросы по сводке' }, chat.element));
    page.replaceChildren(layout);
    report.querySelector('#report-title')?.focus({ preventScroll: true });
  }

  function retryActions() {
    return h('div', { class: 'retry' },
      h('button', { type: 'button', class: 'button button--primary', onClick: generate }, icon('refresh'), 'Запустить заново'),
      h('a', { class: 'button button--secondary', href: '#/' }, 'На главную'));
  }
}

function progressHeader(account, title) {
  return h('header', { class: 'progress-header' },
    h('p', { class: 'report__kicker' }, 'Новая сводка'),
    h('h1', { class: 'progress-header__title', tabindex: '-1' }, title),
    h('p', { class: 'progress-header__lead' }, `${account.role.title} · новости за 30 дней`));
}

// На телефоне сводка и вопросы — две вкладки, на широком экране — две колонки.
function tabs(onSelect, questions) {
  const buttons = [
    ['report', 'Сводка'],
    ['chat', questions ? `Вопросы · ${questions}` : 'Вопросы'],
  ].map(([id, label]) => h('button', {
    type: 'button',
    role: 'tab',
    class: 'tabs__tab',
    'aria-selected': String(id === 'report'),
    dataset: { tab: id },
  }, label));
  const list = h('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Сводка и вопросы' }, buttons);
  list.addEventListener('click', (event) => {
    const button = event.target.closest('[data-tab]');
    if (!button) return;
    buttons.forEach((item) => item.setAttribute('aria-selected', String(item === button)));
    onSelect(button.dataset.tab);
  });
  return list;
}

function missing(error) {
  return h('div', { class: 'empty-page' },
    h('h1', { tabindex: '-1' }, error.status === 404 ? 'Сводка не найдена' : 'Не удалось открыть сводку'),
    h('p', {}, error.status === 404 ? 'Возможно, ссылка устарела или сводка принадлежит другому клиенту.' : error.message),
    h('a', { class: 'button button--primary', href: '#/' }, 'На главную'));
}
