import { useEffect, useState, type ReactNode } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { api, type HealthResponse } from '../api/client';
import { useI18n } from '../i18n/LanguageProvider';
import type { Lang, StringKey } from '../i18n/strings';

function StatusBadge() {
  const { t } = useI18n();
  const [health, setHealth] = useState<HealthResponse | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    const load = () =>
      api
        .healthz(ctrl.signal)
        .then(setHealth)
        .catch(() => {
          if (!ctrl.signal.aborted) setHealth(null);
        });
    load();
    const id = setInterval(load, 30_000);
    return () => {
      ctrl.abort();
      clearInterval(id);
    };
  }, []);

  if (!health) {
    return (
      <span className="flex items-center gap-1.5 text-xs text-red-400">
        <span className="h-2 w-2 rounded-full bg-red-500" />
        {t('kernelOffline')}
      </span>
    );
  }
  return (
    <span className="flex items-center gap-1.5 text-xs text-slate-400">
      <span className="h-2 w-2 rounded-full bg-emerald-500" />
      <span className="hidden sm:inline">{t('kernelOnline')} ·</span>
      <span>{health.llm_reachable ? t('llmOnline') : t('llmOffline')}</span>
    </span>
  );
}

const navClass = ({ isActive }: { isActive: boolean }) =>
  `whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm transition-colors ${
    isActive ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'
  }`;

const PAGE_TITLES: Record<string, StringKey> = {
  '/': 'navOverview',
  '/explorer': 'navExplorer',
  '/compare': 'navCompare',
  '/labs': 'navLabs',
  '/import': 'navImport',
  '/assistant': 'navAssistant',
  '/quality': 'navQuality',
  '/privacy': 'navPrivacy',
};

export function Layout({ children }: { children: ReactNode }) {
  const { t, lang, setLang } = useI18n();
  const location = useLocation();
  const appTitle = t('appTitle');

  useEffect(() => {
    const key = PAGE_TITLES[location.pathname] ?? 'navOverview';
    document.title = `${t(key)} — ${appTitle}`;
  }, [location.pathname, t, appTitle]);

  const navItems: Array<{ to: string; labelKey: StringKey; end?: boolean }> = [
    { to: '/', labelKey: 'navOverview', end: true },
    { to: '/explorer', labelKey: 'navExplorer' },
    { to: '/compare', labelKey: 'navCompare' },
    { to: '/labs', labelKey: 'navLabs' },
    { to: '/import', labelKey: 'navImport' },
    { to: '/assistant', labelKey: 'navAssistant' },
    { to: '/quality', labelKey: 'navQuality' },
    { to: '/privacy', labelKey: 'navPrivacy' },
  ];

  return (
    <div className="flex min-h-full flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-20 focus:rounded-md focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-white"
      >
        {t('skipToMain')}
      </a>
      <p id="app-status" role="status" aria-live="polite" className="sr-only" />
      <header className="sticky top-0 z-10 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-lg font-semibold tracking-tight text-white">{appTitle}</span>
            <nav aria-label={t('navMain')} className="ml-2 flex flex-wrap items-center gap-1">
              {navItems.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.end} className={navClass}>
                  {t(item.labelKey)}
                </NavLink>
              ))}
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <StatusBadge />
            <div className="flex rounded-md border border-slate-700 p-0.5 text-xs">
              {(['en', 'es'] as Lang[]).map((code) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setLang(code)}
                  className={`rounded px-2 py-0.5 uppercase ${
                    lang === code ? 'bg-slate-700 text-white' : 'text-slate-400'
                  }`}
                >
                  {code}
                </button>
              ))}
            </div>
          </div>
        </div>
        <div className="border-t border-slate-800/80 bg-slate-900/70 px-4 py-1.5 text-center text-xs text-slate-300">
          {t('globalDisclaimer')}
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">
        {children}
      </main>
    </div>
  );
}
