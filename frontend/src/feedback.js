// Оценка сводки или ответа: «помогло» — сразу, «не помогло» — с причинами. По этим оценкам
// банк следит за качеством сводок (дашборд в админке).

import { api } from './api.js';
import { h, setText, toast } from './dom.js';
import { icon } from './icons.js';

export const REASONS = [
  ['wrong_facts', 'Неверные факты или цифры'],
  ['not_relevant', 'Не про мою компанию'],
  ['no_action', 'Непонятно, что делать'],
  ['unclear', 'Сложно читать'],
  ['stale', 'Старые новости'],
];
const MAX_COMMENT = 1000;

export function createFeedback({ summaryId, messageId = null, saved = null }) {
  const isAnswer = messageId !== null;
  let current = saved;
  const up = verdictButton('thumbUp', isAnswer ? 'Ответ помог' : 'Да', () =>
    send({ verdict: 'useful', reasons: [], comment: '' }));
  const down = verdictButton('thumbDown', isAnswer ? 'Ответ не помог' : 'Нет', openReasons);
  const status = h('span', { class: 'feedback__status', role: 'status' });
  const chips = REASONS.map(([id, label]) => h('button', {
    type: 'button',
    class: 'feedback__reason',
    'aria-pressed': 'false',
    dataset: { reason: id },
    onClick: (event) => toggle(event.currentTarget),
  }, label));
  const comment = h('textarea', {
    class: 'feedback__comment',
    rows: '2',
    maxlength: String(MAX_COMMENT),
    placeholder: 'Что исправить? Необязательно',
    'aria-label': 'Комментарий к оценке',
  });
  const panel = h('form', { class: 'feedback__panel', hidden: true },
    h('p', { class: 'feedback__panel-title' }, 'Что не так?'),
    h('div', { class: 'feedback__reasons' }, chips),
    comment,
    h('div', { class: 'feedback__panel-actions' },
      h('button', { type: 'submit', class: 'button button--primary button--small' }, 'Отправить'),
      h('button', { type: 'button', class: 'button button--ghost button--small', onClick: closeReasons }, 'Отмена')));
  panel.addEventListener('submit', (event) => {
    event.preventDefault();
    const reasons = chips.filter(isPressed).map((chip) => chip.dataset.reason);
    send({ verdict: 'not_useful', reasons, comment: comment.value.trim() });
  });

  const element = h('div', { class: `feedback${isAnswer ? ' feedback--answer' : ''}` },
    h('div', { class: 'feedback__row' },
      isAnswer ? null : h('span', { class: 'feedback__question' }, 'Сводка помогла?'),
      up, down, status),
    panel);
  sync();
  return element;

  function verdictButton(name, label, onClick) {
    return h('button', {
      type: 'button',
      class: isAnswer ? 'icon-button icon-button--small feedback__verdict' : 'button button--ghost button--small feedback__verdict',
      'aria-pressed': 'false',
      ...(isAnswer ? { 'aria-label': label, title: label } : {}),
      onClick,
    }, icon(name), isAnswer ? null : label);
  }

  function openReasons() {
    for (const chip of chips) chip.setAttribute('aria-pressed', String(current?.reasons?.includes(chip.dataset.reason) ?? false));
    comment.value = current?.verdict === 'not_useful' ? current.comment : '';
    panel.hidden = false;
    chips[0].focus();
  }

  function closeReasons() {
    panel.hidden = true;
    down.focus();
  }

  async function send(body) {
    try {
      current = await api.rate(summaryId, { ...body, message_id: messageId });
    } catch (error) {
      toast(error.message);
      return;
    }
    panel.hidden = true;
    sync();
    setText(status, current.verdict === 'useful' ? 'Спасибо!' : 'Спасибо, учтём.');
  }

  function sync() {
    up.setAttribute('aria-pressed', String(current?.verdict === 'useful'));
    down.setAttribute('aria-pressed', String(current?.verdict === 'not_useful'));
  }
}

function toggle(chip) {
  chip.setAttribute('aria-pressed', String(!isPressed(chip)));
}

function isPressed(chip) {
  return chip.getAttribute('aria-pressed') === 'true';
}
