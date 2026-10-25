// Состояние цепочки шагов агента. Чистые функции: событие на входе — новое состояние на
// выходе, старое не меняется. Сколько будет шагов, заранее неизвестно: шаг появляется,
// когда агент за него берётся.

export const TERMINAL_EVENTS = new Set(['result', 'error', 'cancelled']);
export const FINISHED = new Set(['done', 'warning', 'error', 'skipped']);

export function createChain() {
  return { status: 'idle', runId: null, steps: [], error: '', startedAt: null, finishedAt: null };
}

export function applyEvent(chain, event, now = Date.now()) {
  switch (event.type) {
    case 'started':
      return {
        ...chain,
        status: 'running',
        runId: event.data.run_id ?? chain.runId,
        startedAt: chain.startedAt ?? now,
      };
    case 'step':
      return { ...chain, steps: upsertStep(chain.steps, event.data, now) };
    case 'result':
      return { ...chain, status: 'done', finishedAt: now };
    case 'error':
      return {
        ...chain,
        status: 'error',
        finishedAt: now,
        error: event.data?.message || event.data?.detail || 'Не удалось завершить работу.',
        steps: settleRunning(chain.steps, 'error', now),
      };
    case 'cancelled':
      return {
        ...chain,
        status: 'cancelled',
        finishedAt: now,
        steps: settleRunning(chain.steps, 'skipped', now),
      };
    default:
      return chain;
  }
}

// Итог уже завершённой работы с сервера — для истории и «Как подготовлена».
export function fromSnapshot(snapshot) {
  const status = { done: 'done', failed: 'error', cancelled: 'cancelled' }[snapshot.status] ?? 'running';
  const { steps } = snapshot;
  return {
    ...createChain(),
    status,
    runId: snapshot.run_id,
    // Работа оборвалась на шаге, который так и остался «идущим», — отмечаем его, как вживую.
    steps: status === 'running' ? steps : settleRunning(steps, status === 'error' ? 'error' : 'skipped', null),
    error: snapshot.error ?? '',
    durationMs: snapshot.duration_ms,
  };
}

export function stepElapsed(step, now = Date.now()) {
  if (FINISHED.has(step.status) && step.duration_ms != null) return step.duration_ms;
  if (!step.startedAt) return null;
  return (step.finishedAt ?? now) - step.startedAt;
}

export function chainElapsed(chain, now = Date.now()) {
  if (chain.durationMs != null) return chain.durationMs;
  if (!chain.startedAt) return 0;
  return (chain.finishedAt ?? now) - chain.startedAt;
}

// Пока работа идёт, на виду только последние шаги, а выполненные раньше свёрнуты:
// цепочка не уходит ниже экрана, сколько бы шагов ни сделал агент.
export function foldedSteps(chain, visible) {
  return chain.status === 'running' ? Math.max(0, chain.steps.length - visible) : 0;
}

export function currentStep(chain) {
  return chain.steps.find((step) => step.status === 'running') ?? null;
}

function upsertStep(steps, data, now) {
  const finishedAt = FINISHED.has(data.status) ? now : null;
  const index = steps.findIndex((step) => step.id === data.id);
  if (index === -1) return [...steps, { ...data, startedAt: now, finishedAt }];
  const previous = steps[index];
  const step = { ...previous, ...data, startedAt: previous.startedAt ?? now, finishedAt };
  return steps.map((item, position) => (position === index ? step : item));
}

function settleRunning(steps, status, now) {
  return steps.map((step) => (step.status === 'running' ? { ...step, status, finishedAt: now } : step));
}
