import { parseAnswer, parseSummary, validateInput, MAX_QUESTION } from './model.js';

export class ApiError extends Error {
  constructor(message, status = 0) { super(message); this.name = 'ApiError'; this.status = status; }
}

export function createApi(config, options = {}) {
  const fetcher = options.fetch ?? globalThis.fetch;
  let contextProvider = options.contextProvider ?? (() => ({}));
  const base = (config.apiBaseUrl ?? '').replace(/\/$/, '');
  if (base) {
    const url = new URL(base);
    if (url.protocol !== 'https:' && !(url.protocol === 'http:' && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname))) {
      throw new Error('API должен использовать HTTPS (кроме локальной разработки).');
    }
    if (url.username || url.password || url.search || url.hash) throw new Error('Адрес API не должен содержать секреты, параметры или фрагмент.');
  }

  async function post(path, body, signal, requestId) {
    if (!path.startsWith('/') || path.startsWith('//')) throw new ApiError('Некорректный путь API.');
    const controller = new AbortController();
    let timedOut = false;
    const cancel = () => controller.abort();
    if (signal?.aborted) controller.abort();
    signal?.addEventListener('abort', cancel, { once: true });
    const timer = setTimeout(() => { timedOut = true; controller.abort(); }, config.timeoutMs ?? 120000);
    try {
      const context = contextProvider() ?? {};
      const headers = { 'Content-Type': 'application/json', 'Accept': 'application/json', 'Idempotency-Key': requestId };
      // Token comes only from the trusted host, remains in memory and is never persisted.
      if (context.accessToken) headers.Authorization = `Bearer ${context.accessToken}`;
      const response = await fetcher(`${base}${path}`, {
        method: 'POST', headers, credentials: 'same-origin', signal: controller.signal,
        body: JSON.stringify(body)
      });
      if (!response.ok) {
        const messages = {
          401: 'Сессия истекла. Откройте сервис заново из приложения Альфы.',
          403: 'Нет доступа к этой сводке.',
          404: 'Сводка не найдена. Запросите новую.',
          429: 'Слишком много запросов. Подождите немного и повторите.'
        };
        throw new ApiError(messages[response.status] ?? 'Сервис временно недоступен. Попробуйте ещё раз.', response.status);
      }
      return await response.json();
    } catch (error) {
      if (timedOut) throw new ApiError('Подготовка заняла больше времени, чем ожидалось. Повторите запрос.');
      if (error.name === 'AbortError' || error instanceof ApiError) throw error;
      if (error instanceof SyntaxError) throw new ApiError('Не удалось прочитать ответ сервиса. Попробуйте ещё раз.');
      throw new ApiError('Не удалось связаться с сервисом. Проверьте соединение и повторите.');
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', cancel);
    }
  }

  return {
    setContextProvider(provider) { contextProvider = provider; },
    async summary(_payload = {}, { signal, requestId = crypto.randomUUID() } = {}) {
      // Identity and professional role are resolved by the backend from session auth.
      const payload = { request_id: requestId };
      return parseSummary(await post(config.summaryPath ?? '/api/v1/summaries', payload, signal, requestId));
    },
    async question({ summaryId, conversationId, message }, { signal, requestId = crypto.randomUUID() } = {}) {
      const path = (config.questionPath ?? '/api/v1/summaries/{id}/messages').replace('{id}', encodeURIComponent(summaryId));
      const data = parseAnswer(await post(path, { conversation_id: conversationId, message: validateInput(message, MAX_QUESTION), request_id: requestId }, signal, requestId));
      if (data.conversation_id !== conversationId) throw new ApiError('Ответ относится к другому диалогу. Повторите вопрос.');
      return data;
    }
  };
}
