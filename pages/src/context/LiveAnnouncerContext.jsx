import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';

const LiveAnnouncerContext = createContext({
  announce: () => {},
});

const REANNOUNCE_DELAY_MS = 50;

export function LiveAnnouncerProvider({ children }) {
  const [politeMessage, setPoliteMessage] = useState('');
  const [assertiveMessage, setAssertiveMessage] = useState('');

  const politeTimerRef = useRef(null);
  const assertiveTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      clearTimeout(politeTimerRef.current);
      clearTimeout(assertiveTimerRef.current);
    };
  }, []);

  const announce = useCallback((message, politeness = 'polite') => {
    const text = typeof message === 'string' ? message.trim() : '';
    if (!text) return;

    if (politeness === 'assertive') {
      clearTimeout(assertiveTimerRef.current);
      setAssertiveMessage('');
      assertiveTimerRef.current = setTimeout(() => {
        setAssertiveMessage(text);
      }, REANNOUNCE_DELAY_MS);
      return;
    }

    clearTimeout(politeTimerRef.current);
    setPoliteMessage('');
    politeTimerRef.current = setTimeout(() => {
      setPoliteMessage(text);
    }, REANNOUNCE_DELAY_MS);
  }, []);

  const value = useMemo(() => ({ announce }), [announce]);

  return (
    <LiveAnnouncerContext.Provider value={value}>
      {children}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="sr-only"
      >
        {politeMessage}
      </div>
      <div
        role="alert"
        aria-live="assertive"
        aria-atomic="true"
        className="sr-only"
      >
        {assertiveMessage}
      </div>
    </LiveAnnouncerContext.Provider>
  );
}

export function useLiveAnnouncer() {
  return useContext(LiveAnnouncerContext);
}
