// Цепочка шагов агента: текущий шаг крутится, готовые отмечены галочкой
// и с цифрами, после готовности цепочка сворачивается в одну строку.
// Пока агент работает, видны последние шаги, а выполненные раньше свёрнуты в строку
// «Показать выполненные шаги»: цепочка не уходит ниже экрана.
// Плана нет: строка шага появляется, когда агент за него берётся, — поэтому в шапке
// считаем пройденные шаги, а не «шаг 3 из 8».
//
// Строки шагов создаются один раз и дальше меняются точечно: при полной перерисовке
// сбрасывались бы анимации, выделение текста и прокрутка.

import {
  FINISHED,
  TERMINAL_EVENTS,
  applyEvent,
  chainElapsed,
  createChain,
  foldedSteps,
  fromSnapshot,
  stepElapsed,
} from './chain-state.js';
import { h, setText, sleep, uid } from './dom.js';
import { count, formatClock, formatDuration, plural } from './format.js';
import { icon } from './icons.js';

// Шаг, который завершился мгновенно, всё равно показываем хотя бы столько, иначе строки мигают.
const MIN_STEP_MS = 350;
// Пауза перед результатом, чтобы глаз успел увидеть последнюю галочку.
const RESULT_PAUSE_MS = 300;
// Сколько последних шагов видно, пока агент работает: текущий и три перед ним.
const LIVE_STEPS = 4;
const STATUS_ICONS = { done: 'check', warning: 'alert', error: 'close', skipped: 'minus' };

const TEXTS = {
  summary: {
    running: 'Готовлю сводку',
    done: 'Сводка готова',
    error: 'Не удалось подготовить сводку',
    cancelled: 'Подготовка остановлена',
    toggle: 'Как подготовлена',
  },
  answer: {
    running: 'Ищу ответ',
    done: 'Ответ готов',
    error: 'Не удалось ответить',
    cancelled: 'Остановлено',
    toggle: 'Ход поиска',
  },
};

export function createChainView({ kind = 'summary', snapshot = null, onStop = null, onSettled = null } = {}) {
  const texts = TEXTS[kind];
  let state = snapshot ? fromSnapshot(snapshot) : createChain();
  let expanded = !snapshot || snapshot.status === 'running';
  let showFolded = false;
  let summaryLine = '';
  let timer = null;
  let playing = false;
  let destroyed = false;
  const queue = [];
  const rows = new Map();

  const statusSlot = h('span', { class: 'chain__status', 'aria-hidden': 'true' });
  const title = h('span', { class: 'chain__title' });
  const meta = h('span', { class: 'chain__meta' });
  const clock = h('span', { class: 'chain__clock', 'aria-hidden': 'true' });
  const stopButton = h('button', { type: 'button', class: 'button button--ghost button--small chain__stop', onClick: stop },
    icon('stop'), h('span', {}, 'Остановить'));
  const list = h('ol', { class: 'chain__steps', id: uid('chain-steps') });
  const earlier = h('button', {
    type: 'button',
    class: 'chain__earlier',
    hidden: true,
    'aria-controls': list.id,
    onClick: () => {
      showFolded = true;
      render();
    },
  }, h('span', {}, ''), icon('chevronDown'));
  const toggle = h('button', {
    type: 'button',
    class: 'chain__toggle',
    'aria-expanded': 'false',
    'aria-controls': list.id,
    onClick: () => setExpanded(!expanded),
  }, h('span', {}, texts.toggle), icon('chevronDown'));
  const notice = h('div', { class: 'chain__notice', hidden: true },
    h('span', { class: 'spinner spinner--small' }), 'Соединение прервалось — восстанавливаю…');
  const errorBox = h('p', { class: 'chain__error', role: 'alert', hidden: true });
  const live = h('div', { class: 'sr-only', 'aria-live': 'polite' });

  const element = h('section', { class: `chain chain--${kind}`, 'aria-label': texts.toggle },
    h('div', { class: 'chain__header' },
      statusSlot,
      h('div', { class: 'chain__heading' }, title, meta),
      clock,
      onStop ? stopButton : null,
      toggle),
    notice,
    h('div', { class: 'chain__body' }, h('div', { class: 'chain__body-inner' }, earlier, list)),
    errorBox,
    live);

  render();

  function push(event) {
    queue.push(event);
    if (!playing) play();
  }

  async function play() {
    playing = true;
    while (queue.length && !destroyed) {
      const event = queue.shift();
      await holdBefore(event);
      // Пока ждали, страницу могли закрыть: тогда событие уже никому не нужно.
      if (destroyed) break;
      const before = state;
      state = applyEvent(state, event);
      render();
      announce(before, event);
      if (TERMINAL_EVENTS.has(event.type)) {
        stopClock();
        onSettled?.(event, state);
      } else {
        startClock();
      }
    }
    playing = false;
  }

  async function holdBefore(event) {
    if (event.type === 'step' && FINISHED.has(event.data.status)) {
      const step = state.steps.find((item) => item.id === event.data.id);
      if (step?.startedAt) await sleep(MIN_STEP_MS - (Date.now() - step.startedAt));
    }
    if (event.type === 'result') await sleep(RESULT_PAUSE_MS);
  }

  function render() {
    element.dataset.status = state.status;
    element.classList.toggle('is-collapsed', !expanded);
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.hidden = state.status === 'running' || state.status === 'idle';
    stopButton.hidden = state.status !== 'running';
    renderStatusIcon();
    setText(title, headerTitle());
    setText(meta, headerMeta());
    const folded = showFolded ? 0 : foldedSteps(state, LIVE_STEPS);
    earlier.hidden = !folded;
    setText(earlier.firstChild, `Показать выполненные шаги (${folded})`);
    state.steps.forEach((step, index) => renderStep(step, index, index < folded));
    tick();
    errorBox.hidden = state.status !== 'error' || !state.error;
    setText(errorBox, state.status === 'error' ? state.error : '');
  }

  function renderStatusIcon() {
    const kindOfIcon = { done: 'check', error: 'alert', cancelled: 'minus' }[state.status] ?? 'pulse';
    if (statusSlot.dataset.icon === kindOfIcon) return;
    statusSlot.dataset.icon = kindOfIcon;
    statusSlot.replaceChildren(kindOfIcon === 'pulse' ? h('span', { class: 'chain__pulse' }) : icon(kindOfIcon));
  }

  function headerTitle() {
    if (state.status === 'done') return `${texts.done} за ${formatDuration(chainElapsed(state))}`;
    return texts[state.status] ?? texts.running;
  }

  function headerMeta() {
    const total = state.steps.length;
    const finished = state.steps.filter((step) => FINISHED.has(step.status)).length;
    if (state.status === 'running' || state.status === 'idle') {
      if (!total) return 'Подключаюсь…';
      if (!finished) return '';
      return `${plural(finished, 'Пройден', 'Пройдено', 'Пройдено')} ${count(finished, 'шаг', 'шага', 'шагов')}`;
    }
    if (state.status === 'done') {
      return [count(total, 'шаг', 'шага', 'шагов'), summaryLine].filter(Boolean).join(' · ');
    }
    return '';
  }

  function renderStep(step, index, folded) {
    let row = rows.get(step.id);
    if (!row) {
      row = createRow();
      rows.set(step.id, row);
    }
    if (list.children[index] !== row.element) list.insertBefore(row.element, list.children[index] ?? null);
    row.element.hidden = folded;
    updateRow(row, step);
  }

  function announce(before, event) {
    if (event.type === 'step' && FINISHED.has(event.data.status)) {
      const previous = before.steps.find((step) => step.id === event.data.id);
      if (previous?.status !== event.data.status) live.textContent = event.data.title;
    }
    if (event.type === 'error') live.textContent = state.error;
    if (event.type === 'result') live.textContent = headerTitle();
  }

  function tick() {
    const now = Date.now();
    const running = state.status === 'running';
    clock.hidden = !running;
    if (running) setText(clock, formatClock(chainElapsed(state, now)));
    for (const step of state.steps) {
      const row = rows.get(step.id);
      if (!row) continue;
      // Доли секунды — шум: время показываем, только когда шаг занял хотя бы секунду.
      const elapsed = stepElapsed(step, now);
      const show = elapsed != null && elapsed >= 1000;
      setText(row.time, show ? formatDuration(elapsed) : '');
    }
  }

  function startClock() {
    if (!timer && !destroyed && state.status === 'running') timer = setInterval(tick, 1000);
  }

  function stopClock() {
    clearInterval(timer);
    timer = null;
  }

  function setExpanded(value) {
    expanded = value;
    element.classList.toggle('is-collapsed', !expanded);
    toggle.setAttribute('aria-expanded', String(expanded));
  }

  function stop() {
    stopButton.disabled = true;
    setText(stopButton.lastChild, 'Останавливаю…');
    onStop?.();
  }

  return {
    element,
    push,
    collapse: () => setExpanded(false),
    setReconnecting(on) {
      notice.hidden = !on;
    },
    setSummaryLine(line) {
      summaryLine = line;
      setText(meta, headerMeta());
    },
    destroy() {
      destroyed = true;
      stopClock();
      queue.length = 0;
    },
  };
}

function createRow() {
  const iconSlot = h('span', { class: 'step__icon', 'aria-hidden': 'true' });
  const label = h('span', { class: 'step__title' });
  const time = h('span', { class: 'step__time', 'aria-hidden': 'true' });
  const detail = h('p', { class: 'step__detail', hidden: true });
  const barFill = h('span', { class: 'step__bar-fill' });
  const progressText = h('span', { class: 'step__progress-text' });
  const progress = h('div', { class: 'step__progress', hidden: true },
    h('span', { class: 'step__bar' }, barFill), progressText);
  const outlets = h('p', { class: 'step__outlets', hidden: true });
  const items = h('ul', { class: 'step__items', hidden: true, id: uid('step-items') });
  const more = h('button', { type: 'button', class: 'step__more', hidden: true, 'aria-expanded': 'false', 'aria-controls': items.id },
    h('span', {}, ''), icon('chevronDown'));
  more.addEventListener('click', () => {
    const open = items.hidden;
    items.hidden = !open;
    more.setAttribute('aria-expanded', String(open));
  });
  const element = h('li', { class: 'step' }, iconSlot,
    h('div', { class: 'step__body' }, h('div', { class: 'step__line' }, label, time), detail, progress, outlets, more, items));
  return { element, iconSlot, label, time, detail, progress, barFill, progressText, outlets, items, more, status: null, itemsCount: 0 };
}

function updateRow(row, step) {
  if (row.status !== step.status) {
    row.status = step.status;
    row.element.className = `step step--${step.status}`;
    row.iconSlot.replaceChildren(stepIcon(step.status));
  }
  setText(row.label, step.title);
  setText(row.detail, step.detail || '');
  row.detail.hidden = !step.detail;

  const progress = step.status === 'running' ? step.progress : null;
  row.progress.hidden = !progress?.total;
  if (progress?.total) {
    row.barFill.style.width = `${Math.round((progress.done / progress.total) * 100)}%`;
    setText(row.progressText, `${progress.done} из ${progress.total} ${progress.unit}`);
  }

  const outlets = step.outlets ?? [];
  row.outlets.hidden = !outlets.length;
  const rest = (step.outlets_total ?? outlets.length) - outlets.length;
  setText(row.outlets, outlets.join(' · ') + (rest > 0 ? ` и ещё ${rest}` : ''));

  const items = step.items ?? [];
  if (items.length !== row.itemsCount) {
    row.itemsCount = items.length;
    row.items.replaceChildren(...items.map((item) =>
      h('li', {}, h('span', { class: 'step__item-label' }, item.label), item.detail ? h('span', { class: 'step__item-detail' }, item.detail) : null)));
    setText(row.more.firstChild, `${step.items_title ?? 'Подробнее'} (${items.length})`);
  }
  row.more.hidden = !items.length;
}

function stepIcon(status) {
  if (status === 'running') return h('span', { class: 'spinner' });
  return icon(STATUS_ICONS[status] ?? 'dot');
}
