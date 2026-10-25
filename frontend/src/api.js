// Обращения к API. Вход — cookie-сессия, поэтому изменяющим запросам нужен CSRF-токен
// из cookie csrftoken: без него Django отвечает 403.

const BASE = '/api/v1';

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

let handleUnauthorized = () => {};
export function onUnauthorized(handler) {
  handleUnauthorized = handler;
}

function csrfToken() {
  const cookie = document.cookie.split('; ').find((part) => part.startsWith('csrftoken='));
  return cookie ? decodeURIComponent(cookie.slice('csrftoken='.length)) : '';
}

export async function send(path, { method = 'GET', body, accept = 'application/json', headers = {}, signal } = {}) {
  let response;
  try {
    response = await fetch(BASE + path, {
      method,
      signal,
      credentials: 'same-origin',
      cache: 'no-store',
      headers: {
        Accept: accept,
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(method === 'GET' ? {} : { 'X-CSRFToken': csrfToken() }),
        ...headers,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError(0, 'Нет связи с сервером. Проверьте подключение и попробуйте ещё раз.');
  }
  if (response.status === 401 && !path.startsWith('/auth/')) handleUnauthorized();
  return response;
}

export async function errorFrom(response) {
  const text = await response.text().catch(() => '');
  return new ApiError(response.status, messageFor(response.status, parseErrorBody(text)));
}

// Если клиент просил поток событий, ошибку сервер присылает событием: «data: {…}».
function parseErrorBody(text) {
  const json = text.trimStart().startsWith('{')
    ? text
    : text.split('\n').find((line) => line.startsWith('data: '))?.slice('data: '.length);
  try {
    return json ? JSON.parse(json) : null;
  } catch {
    return null;
  }
}

function messageFor(status, data) {
  if (status === 429) return 'Слишком много запросов. Подождите немного и попробуйте снова.';
  if (status >= 500) return 'Сервис временно недоступен. Попробуйте ещё раз.';
  if (typeof data?.detail === 'string') return data.detail;
  const known = { 401: 'Сессия истекла. Войдите снова.', 403: 'Нет доступа.', 404: 'Не найдено.' };
  return known[status] ?? 'Проверьте данные и попробуйте ещё раз.';
}

async function json(path, options) {
  const response = await send(path, options);
  if (!response.ok) throw await errorFrom(response);
  return response.status === 204 ? null : response.json();
}

function stream(path, options) {
  return send(path, { ...options, accept: 'text/event-stream' });
}

const id = encodeURIComponent;

export const api = {
  session: () => json('/auth/session/'),
  login: (username, password) => json('/auth/login/', { method: 'POST', body: { username, password } }),
  logout: () => json('/auth/logout/', { method: 'POST' }),
  demoAccounts: () => json('/auth/demo-accounts/'),
  topics: () => json('/me/topics/'),
  summaries: () => json('/summaries/'),
  summary: (summaryId) => json(`/summaries/${id(summaryId)}/`),
  cancelRun: (runId) => json(`/runs/${id(runId)}/cancel/`, { method: 'POST' }),
  rate: (summaryId, body) => json(`/summaries/${id(summaryId)}/feedback/`, { method: 'PUT', body }),

  // Потоки событий отдаются как есть: их читает run-stream.js.
  startSummary: (requestId, signal) =>
    stream('/summaries/', { method: 'POST', body: { request_id: requestId }, signal }),
  ask: (summaryId, requestId, message, signal) =>
    stream(`/summaries/${id(summaryId)}/messages/`, {
      method: 'POST',
      body: { request_id: requestId, message },
      signal,
    }),
  runEvents: (runId, after, signal) =>
    stream(`/runs/${id(runId)}/events/`, { headers: { 'Last-Event-ID': String(after) }, signal }),
};
