import React, { useEffect, useState } from 'react';
import { readEntryMode, readRoute, TEAM } from './data.js';
import { ThemeProvider } from './ui.jsx';
import { BankSessionProvider } from './BankSession.jsx';
import { TeamPage, ChoosePage, BankPage } from './Presentation.jsx';
import { Analytics } from './Analytics.jsx';

function Application() {
  const [route, setRoute] = useState(() => readRoute(window.location));
  const [entryMode, setEntryMode] = useState(() => readEntryMode(window.location));
  useEffect(() => {
    const update = () => { setRoute(readRoute(window.location)); const mode = readEntryMode(window.location); if (mode) setEntryMode(mode); };
    window.addEventListener('hashchange', update); window.addEventListener('popstate', update);
    return () => { window.removeEventListener('hashchange', update); window.removeEventListener('popstate', update); };
  }, []);
  useEffect(() => {
    document.title = route === 'team' ? `${TEAM.name} — Анализ бизнеса` : route === 'choose' ? 'Выберите формат — Анализ бизнеса' : route === 'analysis' ? 'Анализ бизнеса — Альфа' : `${route === 'app' ? 'Приложение Альфы' : 'Альфа-Онлайн'} — Анализ бизнеса`;
    window.scrollTo({ top: 0, behavior: 'instant' });
    if (route !== 'analysis') document.querySelector('main')?.focus({ preventScroll: true });
  }, [route]);
  function openAnalysis(mode) { setEntryMode(mode); window.location.hash = `analysis-${mode}`; }
  if (route === 'analysis') return <Analytics entryMode={entryMode} embedded={new URLSearchParams(window.location.search).get('embed') === '1' || entryMode === 'app'}/>;
  if (route === 'team') return <TeamPage/>;
  if (route === 'choose') return <ChoosePage/>;
  return <BankPage key={route} mode={route} onOpen={() => openAnalysis(route)}/>;
}
export function App() { return <ThemeProvider><BankSessionProvider><Application/></BankSessionProvider></ThemeProvider>; }
