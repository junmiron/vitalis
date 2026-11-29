import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { dictionaries, type Lang, type StringKey } from './strings';

interface I18nValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: StringKey) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => {
    let stored: string | null = null;
    try {
      stored = window.localStorage.getItem('vitalis.lang');
    } catch {
      stored = null;
    }
    if (stored === 'en' || stored === 'es') return stored;
    return navigator.language.toLowerCase().startsWith('es') ? 'es' : 'en';
  });
  const setLang = useCallback((next: Lang) => {
    try {
      window.localStorage.setItem('vitalis.lang', next);
    } catch {
      // Storage can be blocked; in-memory language still works for this session.
    }
    setLangState(next);
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const t = useCallback((key: StringKey) => dictionaries[lang][key], [lang]);
  const value = useMemo<I18nValue>(() => ({ lang, setLang, t }), [lang, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error('useI18n must be used within a LanguageProvider');
  return ctx;
}
