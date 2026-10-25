// Уточняющие вопросы по сводке. Пока агент ищет ответ, видна его короткая цепочка шагов.

import { api } from '../api.js';
import { createChainView } from '../chain-view.js';
import { h, toast } from '../dom.js';
import { createFeedback } from '../feedback.js';
import { icon } from '../icons.js';
import { followRun } from '../run-stream.js';
import { citeButton } from './report.js';

const DEFAULT_QUESTIONS = [
  'Что изменится для моей компании, если ключевую ставку повысят до 22%?',
  'Какой риск для моей компании сейчас главный?',
  'Какие действия стоит сделать в первую очередь?',
  'На какую аналитику Альфа-Банка опираются выводы?',
];
const MAX_LENGTH = 2000;
const MAX_INPUT_HEIGHT = 168;

export function createChat({ summaryId, suggested, messages, pendingRunId, feedback = [], signal }) {
  const history = [...messages];
  const ratings = new Map(feedback.filter((item) => item.message_id).map((item) => [item.message_id, item]));
  const rating = (message) => createFeedback({ summaryId, messageId: message.id, saved: ratings.get(message.id) ?? null });
  const chains = new Set();
  const questions = [...new Set([...(suggested || []), ...DEFAULT_QUESTIONS])].slice(0, 4);
  const questionButtons = questions.map(question => h('button', { type: 'button', class: 'suggestion', onClick: () => ask(question) }, question));
  let active = null; // { runId, controller } — ответ, который готовится сейчас

  const log = h('div', { class: 'chat__log', role: 'log', 'aria-live': 'polite', 'aria-relevant': 'additions' });
  const input = h('textarea', {
    class: 'composer__input',
    rows: '1',
    maxlength: String(MAX_LENGTH),
    placeholder: 'Спросите о сводке…',
    'aria-label': 'Вопрос по сводке',
  });
  const sendButton = h('button', { type: 'submit', class: 'composer__send', 'aria-label': 'Отправить вопрос' }, icon('arrowUp'));
  const form = h('form', { class: 'composer' },
    input,
    h('div', { class: 'composer__footer' },
      h('span', { class: 'composer__hint' }, 'Enter — отправить, Shift+Enter — перенос строки'),
      sendButton));
  const element = h('section', { class: 'chat', 'aria-labelledby': 'chat-title' },
    h('header', { class: 'chat__header' },
      h('h2', { id: 'chat-title', class: 'chat__title' }, 'Вопросы по сводке'),
      h('p', { class: 'chat__lead' }, 'Короткие ответы и сценарии для вашей компании.'),
      h('div', { class: 'suggestions chat__suggestions', 'aria-label': 'Быстрые вопросы' }, questionButtons)),
    log,
    form);

  if (history.length) {
    log.append(...history.map((message) => renderMessage(message, rating)));
    requestAnimationFrame(scrollToEnd);
  }
  else log.append(emptyState([], ask));
  if (pendingRunId) resumeAnswer(pendingRunId);

  input.addEventListener('input', resize);
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      // Пока готовится ответ, Enter ничего не делает: остановить ответ можно только кнопкой.
      if (!active) form.requestSubmit();
    }
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (active) {
      if (event.submitter === sendButton) stopAnswer();
      return;
    }
    ask(input.value);
  });
  signal.addEventListener('abort', () => {
    active?.controller.abort();
    chains.forEach((chain) => chain.destroy());
  });

  function ask(text) {
    const question = text.trim();
    if (!question || active) return;
    input.value = '';
    resize();
    log.querySelector('.chat__empty')?.remove();
    const entry = { author: 'user', text: question };
    const userBubble = renderMessage(entry);
    log.append(userBubble);
    history.push(entry);
    const requestId = crypto.randomUUID();
    follow((after, runSignal) => api.ask(summaryId, requestId, question, runSignal), { entry, userBubble });
  }

  function resumeAnswer(runId) {
    follow((after, runSignal) => api.runEvents(runId, after, runSignal), null);
  }

  // Вопрос без ответа убираем целиком: сервер такие вопросы в истории тоже не показывает.
  function forget(asked) {
    asked.userBubble.remove();
    history.splice(history.indexOf(asked.entry), 1);
  }

  function follow(open, asked) {
    const controller = new AbortController();
    active = { runId: null, controller };
    setBusy(true);
    const chain = createChainView({ kind: 'answer', onStop: stopAnswer, onSettled: (event) => settle(event) });
    chains.add(chain);
    const bubble = h('div', { class: 'message message--assistant is-pending' }, chain.element);
    log.append(bubble);
    scrollToEnd();

    followRun((after) => open(after, controller.signal), {
      signal: controller.signal,
      onEvent(event) {
        if (event.type === 'started') active.runId = event.data.run_id;
        chain.setReconnecting(false);
        chain.push(event);
        scrollToEnd();
      },
      onReconnecting: () => chain.setReconnecting(true),
    }).catch((error) => {
      if (!controller.signal.aborted) chain.push({ type: 'error', data: { message: error.message } });
    });

    function settle(event) {
      bubble.classList.remove('is-pending');
      if (event.type === 'result') {
        const message = event.data.message;
        history.push(message);
        bubble.append(richText(message.text, message.sources), messageActions(message), rating(message));
        setTimeout(() => chain.collapse(), 600);
      } else if (event.type === 'cancelled' && asked) {
        // Остановленный вопрос возвращается в поле ввода — его можно поправить и задать снова.
        forget(asked);
        bubble.remove();
        input.value = asked.entry.text;
        resize();
      } else if (event.type === 'error' && asked) {
        bubble.append(h('button', { type: 'button', class: 'button button--ghost button--small', onClick: () => {
          forget(asked);
          bubble.remove();
          ask(asked.entry.text);
        } }, icon('refresh'), 'Спросить ещё раз'));
      }
      active = null;
      setBusy(false);
      scrollToEnd();
      input.focus({ preventScroll: true });
    }
  }

  function stopAnswer() {
    if (active?.runId) api.cancelRun(active.runId).catch(() => {});
  }

  function setBusy(busy) {
    questionButtons.forEach(button => { button.disabled = busy; });
    sendButton.classList.toggle('is-stop', busy);
    sendButton.replaceChildren(icon(busy ? 'stop' : 'arrowUp'));
    sendButton.setAttribute('aria-label', busy ? 'Остановить ответ' : 'Отправить вопрос');
  }

  function resize() {
    input.style.height = 'auto';
    input.style.height = `${Math.min(input.scrollHeight, MAX_INPUT_HEIGHT)}px`;
  }

  function scrollToEnd() {
    log.scrollTo({ top: log.scrollHeight, behavior: 'smooth' });
  }

  return { element, messages: () => history };
}

function emptyState(suggested, ask) {
  return h('div', { class: 'chat__empty' },
    h('span', { class: 'chat__empty-icon' }, icon('chat')),
    h('p', { class: 'chat__empty-title' }, 'Спросите, что важно именно вам'),
    h('p', { class: 'chat__empty-text' }, 'Например, как событие скажется на компании или что пишут про конкретную страну.'),
    suggested.length
      ? h('div', { class: 'suggestions' }, suggested.map((question) =>
        h('button', { type: 'button', class: 'suggestion', onClick: () => ask(question) }, question)))
      : null);
}

function renderMessage(message, rating) {
  if (message.author === 'user') {
    return h('div', { class: 'message message--user' }, h('p', {}, message.text));
  }
  return h('div', { class: 'message message--assistant' }, richText(message.text, message.sources), messageActions(message), rating(message));
}

function messageActions(message) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(message.text);
      toast('Ответ скопирован');
    } catch {
      toast('Не получилось скопировать');
    }
  };
  return h('div', { class: 'message__actions' },
    message.sources?.length
      ? h('span', { class: 'message__sources' }, `Источников: ${message.sources.length}`)
      : null,
    h('button', { type: 'button', class: 'icon-button icon-button--small', 'aria-label': 'Скопировать ответ', onClick: copy }, icon('copy')));
}

// Простой текст ответа: абзацы, списки «- …» и сноски [n] на источники.
function richText(text, sources = []) {
  const content = h('div', { class: 'message__text' });
  let section = content;
  for (let block of text.split(/\n\s*\n/).filter(Boolean)) {
    const heading = block.match(/^## ([^\n]+)(?:\n([\s\S]*))?$/);
    if (heading) {
      section = h('section', { class: heading[1].includes('Альфа-Банка') ? 'message__section message__section--bank' : 'message__section' }, h('h3', {}, heading[1]));
      content.append(section);
      if (!heading[2]) continue;
      block = heading[2];
    }
    const lines = block.split('\n');
    section.append(lines.every(line => line.startsWith('- '))
      ? h('ul', {}, lines.map(line => h('li', {}, withCitations(line.slice(2), sources))))
      : h('p', {}, withCitations(block, sources)));
  }
  return content;
}

function withCitations(text, sources) {
  return text.split(/(\[\d+\])/).map((part) => {
    const match = part.match(/^\[(\d+)\]$/);
    const source = match ? sources[Number(match[1]) - 1] : null;
    return source ? citeButton(Number(match[1]), source) : part;
  });
}
