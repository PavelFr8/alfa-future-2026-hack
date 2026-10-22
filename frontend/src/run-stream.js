// Чтение потока событий работы агента. Если соединение оборвалось, переподключаемся
// к той же работе и дочитываем с последнего полученного события, пока не придёт итог.

import { ApiError, api, errorFrom } from './api.js';
import { TERMINAL_EVENTS } from './chain-state.js';
import { sleep } from './dom.js';
import { createSseParser } from './sse.js';

// Сервер шлёт пинг раз в 15 секунд; тишина дольше — соединение повисло.
const IDLE_MS = 45_000;
const MAX_RECONNECTS = 6;

export async function followRun(openFirst, { onEvent, onReconnecting, signal }) {
  let lastId = 0;
  let runId = null;
  let failures = 0;
  let open = openFirst;
  for (;;) {
    try {
      const terminal = await readEvents(await open(lastId), (event) => {
        if (event.id != null) lastId = event.id;
        if (event.type === 'started') runId = event.data.run_id;
        failures = 0;
        onEvent(event);
      });
      if (terminal) return terminal;
    } catch (error) {
      if (signal?.aborted) throw error;
      if (error instanceof ApiError && error.status > 0 && error.status < 500) throw error;
      if (!runId || failures >= MAX_RECONNECTS) throw error;
    }
    if (!runId) throw new ApiError(0, 'Соединение прервалось. Попробуйте ещё раз.');
    failures += 1;
    onReconnecting?.(failures);
    await sleep(Math.min(1000 * 2 ** (failures - 1), 8000), signal);
    open = (after) => api.runEvents(runId, after, signal);
  }
}

async function readEvents(response, onEvent) {
  if (!response.ok) throw await errorFrom(response);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let terminal = null;
  const parser = createSseParser((event) => {
    if (terminal) return;
    onEvent(event);
    if (TERMINAL_EVENTS.has(event.type)) terminal = event;
  });

  let idle;
  const watchIdle = () => {
    clearTimeout(idle);
    idle = setTimeout(() => reader.cancel().catch(() => {}), IDLE_MS);
  };
  try {
    watchIdle();
    while (!terminal) {
      const { value, done } = await reader.read();
      if (done) break;
      watchIdle();
      parser.push(decoder.decode(value, { stream: true }));
    }
  } finally {
    clearTimeout(idle);
    if (terminal) reader.cancel().catch(() => {});
  }
  return terminal;
}
