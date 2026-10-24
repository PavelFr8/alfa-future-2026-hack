import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { App } from '../src/App.jsx';
import { BANK, TEAM, readEntryMode, readRoute } from '../src/data.js';
import { readSessionContext } from '../src/lib/session.js';
import { fitPreview } from '../src/lib/preview.js';
import { FittedPreview } from '../src/ui.jsx';

const report = { id: 'summary-1', conversation_id: 'conversation-1', title: 'Ответ бэкенда для бухгалтера', summary: 'Точный текст готовой сводки.', sections: [{ title: 'Возможные риски', content: 'Точный текст риска.' }, { title: 'Возможности', content: 'Точный текст возможности.' }], suggested_questions: ['Что это значит?'] };
const response = data => ({ ok: true, json: async () => data });
const go = hash => act(() => { window.location.hash = hash; window.dispatchEvent(new HashChangeEvent('hashchange')); });
beforeEach(() => {
  cleanup(); localStorage.clear(); window.history.replaceState({}, '', '/#team');
  window.ALFA_ANALYTICS_CONFIG = { mode: 'demo', theme: 'light' };
  delete window.ALFA_ANALYTICS_CONTEXT;
  Object.defineProperty(window, 'parent', { configurable: true, value: window });
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} })));
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); Object.defineProperty(window, 'parent', { configurable: true, value: window }); });

describe('React presentation and bank screens', () => {
  it('shows the full team names and keeps the red dot beside the team wordmark', () => {
    render(<App/>);
    for (const { name } of TEAM.members) expect(screen.getByRole('heading', { name })).toBeTruthy();
    expect(document.querySelectorAll('.team-hero .hero-copy .team-person')).toHaveLength(4);
    expect(document.querySelector('.team-wordmark .brand-dot')).toBeTruthy();
    expect(document.title).toContain(TEAM.name);
    expect(screen.getByRole('link', { name: 'Посмотреть проект' }).getAttribute('href')).toBe('#choose');
    expect(document.querySelector('img')).toBeNull();
  });
  it('offers both formats as real markup, without nested interactive controls', () => {
    render(<App/>); go('#choose');
    const links = [screen.getByRole('link', { name: /Открыть приложение/ }), screen.getByRole('link', { name: /Открыть Альфа-Онлайн/ })];
    expect(links.map(a => a.getAttribute('href'))).toEqual(['#app', '#site']);
    for (const link of links) expect(link.querySelector('button, input, a')).toBeNull();
    expect(document.querySelector('img')).toBeNull();
  });
  for (const mode of ['app', 'site']) it(`${mode} has Pavel, card 0000, 67 000 roubles and exactly one working bank button`, () => {
    render(<App/>); go(`#${mode}`);
    const bank = document.querySelector(`[data-bank="${mode}"]`);
    expect(within(bank).getByText(BANK.name)).toBeTruthy();
    expect(within(bank).getAllByText(`${BANK.balance} ₽`).length).toBeGreaterThan(0);
    expect(within(bank).getByLabelText(`Карта, последние цифры ${BANK.card}`)).toBeTruthy();
    expect(within(bank).getAllByRole('button')).toHaveLength(1);
    expect(within(bank).getByRole('button', { name: 'Анализ бизнеса' })).toBeTruthy();
    expect(bank.querySelector('img, input, a')).toBeNull();
  });
  it('starts light, shares the selected theme across routes, and keeps the app mock dark', () => {
    render(<App/>);
    expect(document.documentElement.dataset.theme).toBe('light');
    fireEvent.click(screen.getByRole('button', { name: 'Включить тёмную тему' }));
    expect(document.documentElement.dataset.theme).toBe('dark');
    go('#choose'); expect(document.documentElement.dataset.theme).toBe('dark');
    go('#app'); fireEvent.click(screen.getByRole('button', { name: 'Включить светлую тему' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(document.querySelector('[data-bank="app"]').dataset.theme).toBe('dark');
    go('#site'); expect(document.documentElement.dataset.theme).toBe('light');
  });
  it('opens analytics from the real bank button and preserves the return route on refresh', async () => {
    render(<App/>); go('#app');
    fireEvent.click(within(document.querySelector('[data-bank="app"]')).getByRole('button', { name: 'Анализ бизнеса' }));
    await screen.findByRole('button', { name: 'Получить сводку' });
    expect(window.location.hash).toBe('#analysis-app');
    expect(screen.getByRole('link', { name: 'Вернуться в банк' }).getAttribute('href')).toBe('#app');
    expect(screen.getByRole('button', { name: 'Включить тёмную тему' })).toBeTruthy();
    expect(readRoute(window.location)).toBe('analysis');
    expect(readEntryMode(window.location)).toBe('app');
  });
  it('accepts legacy direct and embedded links without reading identity from the URL', () => {
    for (const pathname of ['/analysis', '/analysis.html']) expect(readRoute({ pathname, hash: '', search: '?from=site' })).toBe('analysis');
    expect(readRoute({ pathname: '/', hash: '', search: '?embed=1' })).toBe('analysis');
    expect(readRoute({ pathname: '/', hash: '#unexpected', search: '' })).toBe('team');
    for (const role of ['Бухгалтер', 'Директор', 'Инженер']) expect(readSessionContext({ userContext: { role } }).user.role).toBe(role);
    expect(readSessionContext(null).user.role).toBe('');
  });
});

describe('complete website miniature', () => {
  it('fits both edges and the full height at phone, tablet and desktop card sizes', () => {
    for (const [width, height] of [[270, 290], [342, 305], [500, 350], [650, 350]]) {
      for (const contentHeight of [480, 650, 900]) {
        const scale = fitPreview(width, height, 900, contentHeight);
        expect(scale).toBeGreaterThan(0);
        expect(900 * scale + 48).toBeLessThanOrEqual(width + .001);
        expect(contentHeight * scale + 48).toBeLessThanOrEqual(height + .001);
      }
    }
    expect(fitPreview(0, 350, 900, 650)).toBe(0);
  });
  it('refits after the card resizes or the content height changes, and releases its observer', () => {
    let width = 500, height = 350, contentHeight = 650, resize;
    const disconnect = vi.fn();
    vi.stubGlobal('ResizeObserver', class {
      constructor(callback) { resize = callback; }
      observe() {}
      disconnect() { disconnect(); }
    });
    const widthSpy = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function () { return this.classList.contains('preview-fit') ? width : 0; });
    const heightSpy = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(function () { return this.classList.contains('preview-fit') ? height : 0; });
    const contentSpy = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function () { return this.classList.contains('preview-fit-canvas') ? contentHeight : 0; });
    try {
      const { container, unmount } = render(<FittedPreview><div>Bank canvas</div></FittedPreview>);
      const canvas = container.querySelector('.preview-fit-canvas');
      expect(canvas.style.transform).toBe(`scale(${fitPreview(width, height, 900, contentHeight)})`);
      width = 270; height = 290;
      act(() => resize());
      expect(canvas.style.transform).toBe(`scale(${fitPreview(width, height, 900, contentHeight)})`);
      contentHeight = 1200;
      act(() => resize());
      expect(canvas.style.transform).toBe(`scale(${fitPreview(width, height, 900, contentHeight)})`);
      unmount();
      expect(disconnect).toHaveBeenCalledOnce();
    } finally { widthSpy.mockRestore(); heightSpy.mockRestore(); contentSpy.mockRestore(); }
  });
});

describe('React analytics with real API adapter', () => {
  function configure() {
    window.history.replaceState({}, '', '/analysis.html?from=site&role=Директор');
    window.ALFA_ANALYTICS_CONFIG = { mode: 'api', apiBaseUrl: 'https://api.example', timeoutMs: 1000 };
    window.ALFA_ANALYTICS_CONTEXT = { accessToken: 'initial-token', companyContext: { name: 'Компания <А>' }, userContext: { name: 'Ирина', role: 'Бухгалтер' } };
  }
  it('waits for the backend, displays its exact result, and sends a follow-up in the same session', async () => {
    configure(); let finish;
    const fetcher = vi.fn((url) => url.endsWith('/messages') ? Promise.resolve(response({ id: 'answer-1', conversation_id: report.conversation_id, answer: 'Точный ответ бэкенда.' })) : new Promise(resolve => { finish = () => resolve(response(report)); }));
    vi.stubGlobal('fetch', fetcher); render(<App/>);
    expect(within(document.querySelector('.readonly-profile')).getByText('Компания <А>')).toBeTruthy();
    expect(screen.getByText('Ирина · Бухгалтер')).toBeTruthy();
    expect(screen.queryByText('Данные компании')).toBeNull();
    expect(document.querySelector('select, input')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Получить сводку' }));
    expect(screen.getByRole('heading', { name: 'Ожидаем сводку' })).toBeTruthy();
    expect(screen.queryByText(report.summary)).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
    const request = fetcher.mock.calls[0][1];
    expect(Object.keys(JSON.parse(request.body))).toEqual(['request_id']);
    expect(request.headers.Authorization).toBe('Bearer initial-token');
    await act(async () => finish());
    expect(screen.getByText(report.summary)).toBeTruthy();
    expect(screen.getByText('Точный текст риска.')).toBeTruthy();
    expect(document.querySelector('.report-arriving')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: 'Уточняющий вопрос' }), { target: { value: 'Уточните риск' } });
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));
    await screen.findByText('Точный ответ бэкенда.');
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toMatchObject({ conversation_id: report.conversation_id, message: 'Уточните риск' });
    expect(fetcher.mock.calls[1][1].headers.Authorization).toBe('Bearer initial-token');
    expect(document.querySelector('.report-arriving')).toBeNull();
  });
  it('cancels a pending summary immediately and does not insert a late response', async () => {
    configure(); let finish;
    const fetcher = vi.fn(() => new Promise(resolve => { finish = () => resolve(response(report)); }));
    vi.stubGlobal('fetch', fetcher); render(<App/>);
    fireEvent.click(screen.getByRole('button', { name: 'Получить сводку' }));
    fireEvent.click(screen.getByRole('button', { name: 'Отменить запрос' }));
    expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
    expect(screen.getByRole('button', { name: 'Получить сводку' })).toBeTruthy();
    await act(async () => finish());
    expect(screen.queryByText(report.summary)).toBeNull();
  });
  it('clears old reports when the trusted bank host changes user, ignoring other senders', async () => {
    configure(); window.ALFA_ANALYTICS_CONFIG.parentOrigin = 'https://bank.example';
    const frame = document.createElement('iframe'); document.body.append(frame);
    const host = frame.contentWindow;
    Object.defineProperty(window, 'parent', { configurable: true, value: host });
    let finish;
    const fetcher = vi.fn(() => new Promise(resolve => { finish = () => resolve(response(report)); }));
    vi.stubGlobal('fetch', fetcher); render(<App/>);
    fireEvent.click(screen.getByRole('button', { name: 'Получить сводку' }));
    const payload = { accessToken: 'next-user', companyContext: { name: 'Компания Б' }, userContext: { role: 'Инженер' } };
    act(() => window.dispatchEvent(new MessageEvent('message', { source: host, origin: 'https://untrusted.example', data: { type: 'alfa-analytics:init', payload } })));
    expect(screen.queryByText('Компания Б')).toBeNull();
    act(() => window.dispatchEvent(new MessageEvent('message', { source: host, origin: 'https://bank.example', data: { type: 'alfa-analytics:init', payload } })));
    await waitFor(() => expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true));
    expect(within(document.querySelector('.readonly-profile')).getByText('Компания Б')).toBeTruthy();
    expect(screen.getByText('Инженер')).toBeTruthy();
    expect(screen.queryByText('Ирина · Бухгалтер')).toBeNull();
    await act(async () => finish());
    expect(screen.queryByText(report.summary)).toBeNull();
    frame.remove();
  });
  it('shows backend failure as an error and offers the summary action again', async () => {
    configure(); vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 503 })));
    render(<App/>); fireEvent.click(screen.getByRole('button', { name: 'Получить сводку' }));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Получить сводку' })).toBeTruthy();
  });
});
