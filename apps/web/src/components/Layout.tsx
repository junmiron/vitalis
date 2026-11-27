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
      <span className="flex items-center gap-1.5 text-xs text-red-400" title={t('engineTooltip')}>
        <span aria-hidden="true" className="h-2 w-2 rounded-full bg-red-500" />
        {t('kernelOffline')}
      </span>
    );
  }
  return (
    <span className="flex items-center gap-1.5 text-xs text-slate-400" title={t('engineTooltip')}>
      <span aria-hidden="true" className="h-2 w-2 rounded-full bg-emerald-500" />
      <span className="hidden sm:inline">{t('kernelOnline')} ·</span>
      <span>{health.llm_reachable ? t('llmOnline') : t('llmOffline')}</span>
    </span>
  );
}

const navClass = ({ isActive }: { isActive: boolean }) =>
  `whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm transition-colors ${
    isActive ? 'bg-slate-800 text-white ring-1 ring-slate-700' : 'text-slate-400 hover:text-slate-200'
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

  const exploreItems: Array<{ to: string; labelKey: StringKey; end?: boolean }> = [
    { to: '/', labelKey: 'navOverview', end: true },
    { to: '/explorer', labelKey: 'navExplorer' },
    { to: '/compare', labelKey: 'navCompare' },
    { to: '/labs', labelKey: 'navLabs' },
    { to: '/assistant', labelKey: 'navAssistant' },
  ];

  const manageItems: Array<{ to: string; labelKey: StringKey }> = [
    { to: '/import', labelKey: 'navImport' },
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
      <header className="sticky top-0 z-10 border-b border-slate-800 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-2.5">
          <span className="text-lg font-semibold tracking-tight text-white">{appTitle}</span>
          <div className="flex items-center gap-3">
            <StatusBadge />
            <div
              role="group"
              aria-label={t('langSwitchLabel')}
              className="flex rounded-md border border-slate-700 p-0.5 text-xs"
            >
              {(['en', 'es'] as Lang[]).map((code) => (
                <button
                  key={code}
                  type="button"
                  aria-pressed={lang === code}
                  onClick={() => setLang(code)}
                  className={`rounded px-2 py-0.5 uppercase ${
                    lang === code ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {code}
                </button>
              ))}
            </div>
          </div>
          <nav
            aria-label={t('navMain')}
            className="flex w-full flex-nowrap items-center gap-1 overflow-x-auto pb-0.5 lg:order-none lg:w-auto lg:flex-wrap lg:overflow-visible lg:pb-0"
          >
            {exploreItems.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={navClass}>
                {t(item.labelKey)}
              </NavLink>
            ))}
            <span aria-hidden="true" className="mx-1 hidden h-4 w-px bg-slate-800 lg:inline-block" />
            {manageItems.map((item) => (
              <NavLink key={item.to} to={item.to} className={navClass}>
                {t(item.labelKey)}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>
      <div className="border-b border-slate-800/80 bg-slate-900/70 px-4 py-1.5 text-center text-xs text-slate-300">
        {t('globalDisclaimer')}
      </div>
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">
        {children}
      </main>
    </div>
  );
}
