import React, { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { TEAM } from './data.js';
import { fitPreview } from './lib/preview.js';

const ThemeContext = createContext(null);
export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(() => {
    const host = window.ALFA_ANALYTICS_CONTEXT?.theme;
    if (['light', 'dark'].includes(host)) return host;
    try { const saved = localStorage.getItem('alfa-presentation-theme'); if (['light', 'dark'].includes(saved)) return saved; } catch { /* Storage is optional. */ }
    return window.ALFA_ANALYTICS_CONFIG?.theme === 'dark' ? 'dark' : 'light';
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'light' ? '#ffffff' : '#111112');
    try { localStorage.setItem('alfa-presentation-theme', theme); } catch { /* Theme also works without storage. */ }
  }, [theme]);
  return <ThemeContext.Provider value={{ theme, setTheme }}>{children}</ThemeContext.Provider>;
}
export const useTheme = () => useContext(ThemeContext);

const paths = {
  sun: <><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></>,
  moon: <path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10z"/>,
  home: <><path d="m3 10 9-7 9 7v11h-7v-7h-4v7H3z"/></>,
  payments: <><path d="M4 8h15m-4-4 4 4-4 4M20 16H5m4-4-4 4 4 4"/></>,
  heart: <path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0l-1 1-1-1a5.5 5.5 0 0 0-7.8 7.8L12 21l8.8-8.6a5.5 5.5 0 0 0 0-7.8z"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  chat: <path d="M21 11a9 9 0 0 1-9 9H4l-2 2V11a9.5 9.5 0 0 1 19 0zM7 8h10M7 12h6"/>,
  search: <><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></>,
  qr: <><path d="M3 8V3h5m8 0h5v5m0 8v5h-5M8 21H3v-5"/><path d="M7 7h3v3H7zm7 0h3v3h-3zM7 14h3v3H7zm7 0h3v3h-3z"/></>,
  plus: <path d="M12 4v16M4 12h16"/>,
  chart: <path d="m3 17 6-6 4 3 8-9m-6 0h6v6"/>,
  arrow: <path d="M5 12h14m-6-6 6 6-6 6"/>,
  person: <><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/></>,
  phone: <><rect x="6" y="2" width="12" height="20" rx="3"/><path d="M10 18h4"/></>,
  close: <path d="m6 6 12 12M6 18 18 6"/>,
  copy: <><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V3H3v13h5"/></>,
  download: <path d="M12 3v12m-5-5 5 5 5-5M5 16v5h14v-5"/>,
  menu: <path d="M4 6h16M4 12h16M4 18h16"/>,
  info: <><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/></>
};
export function Icon({ name, ...props }) { return <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>{paths[name]}</svg>; }
export function AlfaMark({ small = false }) { return <span className={`alfa-mark${small ? ' small' : ''}`} aria-label="Альфа-Банк">А<span/></span>; }
export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const label = theme === 'light' ? 'Включить тёмную тему' : 'Включить светлую тему';
  return <button className="theme-toggle" type="button" aria-label={label} title={label} onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}><Icon name={theme === 'light' ? 'moon' : 'sun'}/></button>;
}
export function Header({ route }) {
  return <header className="main-header"><a className="team-wordmark" href="#team" aria-label={`${TEAM.name} — главная`}><span>{TEAM.name}<i className="brand-dot"/></span></a><nav aria-label="Навигация"><a className="header-team-link" href="#team" aria-current={route === 'team' ? 'page' : undefined}>Команда</a><a href="#choose" aria-current={route === 'choose' ? 'page' : undefined}>Проект</a><ThemeToggle/></nav></header>;
}
export function Tilt({ children, className = '' }) {
  const ref = useRef(null);
  function move(event) {
    if (event.pointerType !== 'mouse' || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const bounds = ref.current.getBoundingClientRect();
    ref.current.style.setProperty('--rx', `${-(event.clientY - bounds.top - bounds.height / 2) / bounds.height * 5}deg`);
    ref.current.style.setProperty('--ry', `${(event.clientX - bounds.left - bounds.width / 2) / bounds.width * 5}deg`);
  }
  function reset() { ref.current?.style.setProperty('--rx', '0deg'); ref.current?.style.setProperty('--ry', '0deg'); }
  return <div ref={ref} className={`tilt ${className}`} onPointerMove={move} onPointerLeave={reset}>{children}</div>;
}
export function FittedPreview({ children, width = 900 }) {
  const viewport = useRef(null);
  const canvas = useRef(null);
  const [layout, setLayout] = useState({ scale: 0, width: 0, height: 0 });
  useLayoutEffect(() => {
    function measure() {
      const height = canvas.current.offsetHeight;
      const scale = fitPreview(viewport.current.clientWidth, viewport.current.clientHeight, width, height);
      setLayout({ scale, width: width * scale, height: height * scale });
    }
    measure();
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null;
    observer?.observe(viewport.current);
    observer?.observe(canvas.current);
    window.addEventListener('resize', measure);
    return () => { observer?.disconnect(); window.removeEventListener('resize', measure); };
  }, [width]);
  return <div className="preview-fit" ref={viewport} aria-hidden="true">
    <div className="preview-fit-position" style={{ width: layout.width, height: layout.height }}>
      <div className="preview-fit-tilt">
        <div className="preview-fit-canvas" ref={canvas} style={{ width, transform: `scale(${layout.scale})`, visibility: layout.scale ? 'visible' : 'hidden' }}>{children}</div>
      </div>
    </div>
  </div>;
}
export function PlainText({ value }) {
  return String(value).split(/\n\s*\n/).filter(Boolean).map((paragraph, index) => {
    const lines = paragraph.split('\n');
    return lines.every(line => /^[-•]\s/.test(line))
      ? <ul key={index}>{lines.map((line, i) => <li key={i}>{line.replace(/^[-•]\s/, '')}</li>)}</ul>
      : <p key={index}>{lines.map((line, i) => <React.Fragment key={i}>{i > 0 && <br/>}{line}</React.Fragment>)}</p>;
  });
}
