// Состояние цепочки шагов агента. Чистые функции: событие на входе — новое состояние на
// выходе, старое не меняется.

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
        steps: withPlan(chain.steps, event.data.plan ?? []),
      };
    case 'step':
      return { ...chain, steps: upsertStep(chain.steps, event.data, now) };
    case 'result':
      return {
        ...chain,
        status: 'done',
        finishedAt: now,
        steps: chain.steps.filter((step) => step.status !== 'pending'),
      };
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
  const steps = snapshot.steps.map((step) => ({ planTitle: step.title, ...step }));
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

export function currentStep(chain) {
  return chain.steps.find((step) => step.status === 'running') ?? null;
}

function withPlan(steps, plan) {
  const known = new Map(steps.map((step) => [step.id, step]));
  const planned = plan.map((item) => known.get(item.id) ?? pendingStep(item));
  const unplanned = steps.filter((step) => !plan.some((item) => item.id === step.id));
  return [...planned, ...unplanned];
}

function pendingStep({ id, title }) {
  return { id, title, planTitle: title, status: 'pending', detail: '' };
}

function upsertStep(steps, data, now) {
  const finishedAt = FINISHED.has(data.status) ? now : null;
  const index = steps.findIndex((step) => step.id === data.id);
  if (index === -1) {
    // Шага не было в плане (агент решил поискать ещё): ставим его перед первым не начатым.
    const step = { planTitle: data.title, ...data, startedAt: now, finishedAt };
    const firstPending = steps.findIndex((item) => item.status === 'pending');
    if (firstPending === -1) return [...steps, step];
    return [...steps.slice(0, firstPending), step, ...steps.slice(firstPending)];
  }
  const previous = steps[index];
  const step = { ...previous, ...data, startedAt: previous.startedAt ?? now, finishedAt };
  return steps.map((item, position) => (position === index ? step : item));
}

function settleRunning(steps, status, now) {
  return steps.map((step) => (step.status === 'running' ? { ...step, status, finishedAt: now } : step));
}
