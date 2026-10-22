import React, { createContext, useContext, useEffect, useRef, useState } from 'react';
import { readSessionContext } from './lib/session.js';
import { useTheme } from './ui.jsx';

const Session = createContext(null);
export const useBankSession = () => useContext(Session);
export function BankSessionProvider({ children }) {
  const [context, setContext] = useState(() => readSessionContext(window.ALFA_ANALYTICS_CONTEXT));
  const [revision, setRevision] = useState(0);
  const contextRef = useRef(context);
  const generation = useRef(0);
  const { setTheme } = useTheme();
  useEffect(() => {
    if (contextRef.current.theme) setTheme(contextRef.current.theme);
    const config = window.ALFA_ANALYTICS_CONFIG ?? {};
    let origin;
    try { const url = new URL(config.parentOrigin); if (url.protocol === 'https:' && url.origin === config.parentOrigin) origin = url.origin; } catch { /* A standalone cookie session needs no bridge. */ }
    if (!origin || window.parent === window) return;
    function initialize(event) {
      if (event.origin !== origin || event.source !== window.parent || event.data?.type !== 'alfa-analytics:init') return;
      const payload = event.data.payload;
      if (!payload || typeof payload !== 'object') return;
      const next = readSessionContext(payload);
      contextRef.current = next;
      generation.current += 1;
      setContext(next);
      setRevision(generation.current);
      if (next.theme) setTheme(next.theme);
      window.parent.postMessage({ type: 'alfa-analytics:initialized' }, origin);
    }
    window.addEventListener('message', initialize);
    window.parent.postMessage({ type: 'alfa-analytics:ready' }, origin);
    return () => window.removeEventListener('message', initialize);
  }, [setTheme]);
  return <Session.Provider value={{ context, contextRef, generation, revision }}>{children}</Session.Provider>;
}
