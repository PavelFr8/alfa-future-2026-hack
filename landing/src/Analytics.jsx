import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createApi } from './lib/api.js';
import { demoApi } from './lib/demo.js';
import { formatDate, MAX_QUESTION, toMarkdown, validateInput } from './lib/model.js';
import { AlfaMark, Icon, PlainText, ThemeToggle } from './ui.jsx';
import { useBankSession } from './BankSession.jsx';

function Waiting({ demo, onCancel, mainRef }) {
  return <main ref={mainRef} className="waiting-page" tabIndex={-1} aria-labelledby="waiting-title"><div className="waiting-document" aria-hidden="true"><span className="waiting-red-mark"/><i/><i/><i/><div><i/><i/></div></div><h1 id="waiting-title">{demo ? 'Открываем пример сводки' : 'Ожидаем сводку'}</h1><p role="status">{demo ? 'Сейчас появится демонстрационный пример.' : 'Новости, риски и возможности появятся здесь.'}</p><span className="waiting-indicator" aria-hidden="true"/><button className="button secondary" onClick={onCancel}>Отменить запрос</button></main>;
}
export function Analytics({ entryMode, embedded = false }) {
  const config = window.ALFA_ANALYTICS_CONFIG ?? {};
  const demo = config.mode !== 'api';
  const { context, contextRef, generation, revision } = useBankSession();
  const api = useMemo(() => demo ? demoApi : createApi(config, { contextProvider: () => contextRef.current }), [config, contextRef, demo]);
  const [phase, setPhase] = useState('home');
  const [threads, setThreads] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [tab, setTab] = useState('report');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [arriving, setArriving] = useState(false);
  const operation = useRef(null);
  const main = useRef(null);
  const chat = useRef(null);
  const active = threads.find(t => t.id === activeId);
  const updateThread = (id, fn) => setThreads(list => list.map(t => t.id === id ? fn(t) : t));

  useEffect(() => {
    operation.current?.controller.abort(); operation.current = null;
    setThreads([]); setActiveId(null); setPhase('home'); setBusy(null); setError(''); setNotice(''); setArriving(false);
    return () => { operation.current?.controller.abort(); operation.current = null; };
  }, [revision]);
  useEffect(() => { main.current?.focus({ preventScroll: true }); }, [phase, activeId]);
  useEffect(() => { if (chat.current) chat.current.scrollTop = chat.current.scrollHeight; }, [active?.messages.length, busy, tab]);

  function cancel() {
    const op = operation.current;
    if (!op) return;
    operation.current = null; op.controller.abort(); setBusy(null);
    if (op.kind === 'summary') setPhase('home');
    else updateThread(op.threadId, t => ({ ...t, draft: op.question, retry: { key: op.key, question: op.question }, messages: t.messages.filter(m => m.requestId !== op.key) }));
  }
  function newSummary() { cancel(); setPhase('home'); setActiveId(null); setSidebarOpen(false); setError(''); setNotice(''); setArriving(false); }
  async function requestSummary() {
    if (operation.current) return;
    const op = { kind: 'summary', controller: new AbortController(), key: crypto.randomUUID(), generation: generation.current };
    operation.current = op; setBusy(op); setError(''); setNotice(''); setPhase('loading'); setSidebarOpen(false); setArriving(false);
    try {
      const report = await api.summary({}, { signal: op.controller.signal, requestId: op.key });
      if (operation.current !== op || generation.current !== op.generation) return;
      const thread = { id: crypto.randomUUID(), report, messages: [], draft: '', error: '', retry: null };
      setThreads(list => [thread, ...list]); setActiveId(thread.id); setPhase('report'); setTab('report'); setArriving(true);
    } catch (failure) {
      if (operation.current !== op || generation.current !== op.generation) return;
      setPhase('home'); if (failure.name !== 'AbortError') setError(failure.message);
    } finally {
      if (operation.current === op) { operation.current = null; setBusy(null); }
    }
  }
  async function askQuestion() {
    if (!active || operation.current) return;
    let question;
    try { question = validateInput(active.draft, MAX_QUESTION); } catch (failure) { updateThread(active.id, t => ({ ...t, error: failure.message })); return; }
    const key = active.retry?.question === question ? active.retry.key : crypto.randomUUID();
    const op = { kind: 'question', key, question, threadId: active.id, controller: new AbortController(), generation: generation.current };
    operation.current = op; setBusy(op); setTab('chat'); setArriving(false);
    updateThread(active.id, t => ({ ...t, draft: '', error: '', messages: [...t.messages, { role: 'user', text: question, requestId: key }] }));
    try {
      const answer = await api.question({ summaryId: active.report.id, conversationId: active.report.conversation_id, message: question }, { signal: op.controller.signal, requestId: key });
      if (operation.current !== op || generation.current !== op.generation) return;
      updateThread(op.threadId, t => ({ ...t, retry: null, messages: [...t.messages, { role: 'assistant', text: answer.answer }] }));
    } catch (failure) {
      if (operation.current !== op || generation.current !== op.generation) return;
      updateThread(op.threadId, t => ({ ...t, draft: question, error: failure.name === 'AbortError' ? '' : failure.message, retry: { key, question }, messages: t.messages.filter(m => m.requestId !== key) }));
    } finally {
      if (operation.current === op) { operation.current = null; setBusy(null); }
    }
  }
  async function exportReport(download) {
    if (!active) return;
    const text = `${demo ? 'ДЕМОНСТРАЦИОННЫЙ ПРИМЕР\n\n' : ''}${toMarkdown(active.report, active.messages)}`;
    if (download) {
      const url = URL.createObjectURL(new Blob([text], { type: 'text/markdown;charset=utf-8' }));
      const link = document.createElement('a'); link.href = url; link.download = demo ? 'demo-summary.md' : 'business-summary.md'; link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000); setNotice('Сводка скачана');
    } else {
      try { await navigator.clipboard.writeText(text); setNotice('Сводка скопирована'); } catch { setNotice('Копирование недоступно. Можно скачать сводку.'); }
    }
  }
  const profile = [context.company.name, context.user.name, context.user.role].filter(Boolean);
  const questionBusy = busy?.kind === 'question' && busy.threadId === activeId;
  return <div className={`analytics ${embedded ? 'is-embedded' : ''}`}><header className="analytics-header"><div className="analytics-brand"><AlfaMark/><span>Анализ бизнеса</span></div><div className="analytics-header-actions"><a href={entryMode ? `#${entryMode}` : '#choose'}>{entryMode ? 'Вернуться в банк' : 'К проекту'}</a><ThemeToggle/></div></header><div className="analytics-layout"><aside className={`summary-sidebar ${sidebarOpen ? 'open' : ''}`}><div className="sidebar-top"><h2>Ваши сводки</h2><button className="icon-button sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="Закрыть историю"><Icon name="close"/></button></div><button className="button secondary" onClick={newSummary}>Новая сводка</button><nav aria-label="История сводок">{threads.length ? threads.map(thread => <button key={thread.id} className={activeId === thread.id ? 'active' : ''} onClick={() => { cancel(); setActiveId(thread.id); setPhase('report'); setTab('report'); setSidebarOpen(false); setArriving(false); }}>{thread.report.title}</button>) : <p className="empty-history">Здесь появятся ваши сводки</p>}</nav><div className="sidebar-footer">{profile.length > 0 && <div className="readonly-profile"><strong>{profile[0]}</strong><span>{profile.slice(1).join(' · ')}</span></div>}<p>История доступна до обновления страницы.</p><a href="#team">Команда проекта</a></div></aside>{sidebarOpen && <button className="sidebar-backdrop" aria-label="Закрыть историю" onClick={() => setSidebarOpen(false)}/>}<div className="analytics-body"><div className="analytics-toolbar"><button className="icon-button history-toggle" aria-label="Открыть историю" onClick={() => setSidebarOpen(true)}><Icon name="menu"/></button><span>{demo ? 'Демонстрационный пример' : context.company.name || 'Сводка для вашей компании'}</span><button className="quiet-button" onClick={() => setHelpOpen(v => !v)} aria-expanded={helpOpen}>Как это работает</button></div>{helpOpen && <section className="analytics-help"><h2>Нажмите «Получить сводку»</h2><p>Бэкенд учитывает вашу компанию и роль. Он присылает готовые новости, риски и возможности. После этого можно задать уточняющий вопрос.</p>{demo && <p>Сейчас показаны вымышленные события и заранее подготовленные ответы.</p>}</section>}{notice && <p className="inline-notice" role="status">{notice}</p>}{phase === 'home' && <main className="summary-home" ref={main} tabIndex={-1}><div className="summary-home-copy"><p className="summary-eyebrow">Анализ бизнеса</p><h1>Новости для<br/>вашего бизнеса</h1><p>Сводка событий, возможные риски и возможности с учётом вашей компании и роли.</p><button className="button primary" onClick={requestSummary}>Получить сводку</button>{error && <div className="error-box" role="alert">{error}</div>}{demo && <p className="demo-note">Демо · сервис пока не подключён</p>}</div><div className="summary-home-paper" aria-hidden="true"><span>Сводка новостей</span><i/><i/><i/><div><span>Риски</span><span>Возможности</span></div></div></main>}{phase === 'loading' && <Waiting demo={demo} mainRef={main} onCancel={() => { cancel(); setNotice('Запрос отменён'); }}/>}{phase === 'report' && active && <main className={`summary-result ${arriving ? 'report-arriving' : ''}`} key={active.id} ref={main} tabIndex={-1} onAnimationEnd={() => setArriving(false)}><div className="report-toolbar"><span>{demo ? 'Пример сводки' : 'Сводка'}{active.report.generated_at && ` · ${formatDate(active.report.generated_at)} МСК`}</span><div><button className="icon-button" aria-label="Скопировать сводку" onClick={() => exportReport(false)}><Icon name="copy"/></button><button className="icon-button" aria-label="Скачать сводку" onClick={() => exportReport(true)}><Icon name="download"/></button></div></div><div className="report-mobile-tabs" role="tablist" aria-label="Сводка и обсуждение">{['report','chat'].map((name, i) => <button key={name} id={`tab-${name}`} role="tab" aria-controls={`panel-${name}`} aria-selected={tab === name} tabIndex={tab === name ? 0 : -1} onClick={() => setTab(name)} onKeyDown={event => { if (['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) { event.preventDefault(); const next = event.key === 'Home' ? 'report' : event.key === 'End' ? 'chat' : tab === 'report' ? 'chat' : 'report'; setTab(next); document.getElementById(`tab-${next}`)?.focus(); } }}>{i === 0 ? 'Сводка' : 'Обсуждение'}</button>)}</div><div className="report-columns" data-tab={tab}><article className="report-document" id="panel-report" aria-label="Сводка">{demo && <p className="demo-note">Демо · вымышленные события</p>}<h1>{active.report.title}</h1><section className="report-news"><h2>Сводка новостей</h2><div className="prose"><PlainText value={active.report.summary}/></div></section>{active.report.sections.map((section, index) => <section className="report-section" key={index}><h2>{section.title}</h2><div className="prose"><PlainText value={section.content}/></div></section>)}{active.report.sources.length > 0 && <details className="report-sources"><summary>Источники · {active.report.sources.length}</summary>{active.report.sources.map((source, i) => <div key={i}>{source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a> : <span>{source.title}</span>}{source.publisher && <small>{source.publisher}</small>}</div>)}</details>}</article><section className="discussion" id="panel-chat" aria-labelledby="discussion-title"><h2 id="discussion-title">Вопросы по сводке</h2><div className="discussion-log" ref={chat} role="log" aria-live="polite" aria-relevant="additions text">{active.messages.length === 0 && <><p className="chat-placeholder">Что хотите уточнить?</p><div className="question-suggestions">{active.report.suggested_questions.map(question => <button key={question} onClick={() => { updateThread(active.id, t => ({ ...t, draft: question })); document.getElementById('question')?.focus(); }}>{question}</button>)}</div></>}{active.messages.map((message, i) => <div key={i} className={`chat-message ${message.role}`}><span>{message.role === 'user' ? 'Вы' : demo ? 'Пример ответа' : 'Ответ'}</span><div className="prose"><PlainText value={message.text}/></div></div>)}{questionBusy && <p className="answer-waiting" role="status">Ожидаем ответ<span aria-hidden="true">•••</span></p>}</div><form className="question-form" onSubmit={event => { event.preventDefault(); askQuestion(); }}>{active.error && <div className="error-box" role="alert">{active.error}</div>}<label className="visually-hidden" htmlFor="question">Уточняющий вопрос</label><textarea id="question" name="question" placeholder="Задайте вопрос по сводке" rows={3} maxLength={MAX_QUESTION} disabled={Boolean(questionBusy)} value={active.draft} onChange={event => updateThread(active.id, t => ({ ...t, draft: event.target.value }))} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); askQuestion(); } }}/><div>{demo && <span>Демо · готовый пример ответа</span>}{questionBusy ? <button type="button" className="button secondary" onClick={cancel}>Отменить</button> : <button type="submit" className="button primary">Отправить</button>}</div></form></section></div></main>}</div></div></div>;
}
