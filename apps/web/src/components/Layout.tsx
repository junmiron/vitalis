import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { api, type HealthResponse } from '../api/client';
import { demoMode } from '../demo/config';
import { useI18n } from '../i18n/LanguageProvider';
import type { Lang, StringKey } from '../i18n/strings';
import { SegmentedControl } from './SegmentedControl';

function BrandMark() {
  return (
    <svg
      width="26"
      height="26"
      viewBox="0 0 28 28"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <defs>
        <linearGradient id="vitalis-brand-g" x1="2" y1="2" x2="26" y2="26" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#38bdf8" />
          <stop offset="55%" stopColor="#818cf8" />
          <stop offset="100%" stopColor="#2dd4bf" />
        </linearGradient>
      </defs>
      <rect
        x="1.5"
        y="1.5"
        width="25"
        height="25"
        rx="7"
        fill="rgba(16, 24, 43, 0.9)"
        stroke="url(#vitalis-brand-g)"
        strokeWidth="1.5"
      />
      <path
        d="M5.5 15h4l2.2-5.5 3.6 9.5 2.4-6 1.8 2h3"
        stroke="url(#vitalis-brand-g)"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function StatusBadge({ health }: { health: HealthResponse | null }) {
  const { t } = useI18n();

  if (!health) {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-full border border-red-900/60 bg-red-950/30 px-2.5 py-0.5 text-xs text-red-300"
        title={t('engineTooltip')}
      >
        <span aria-hidden="true" className="h-2 w-2 rounded-full bg-red-400" />
        {t('kernelOffline')}
      </span>
    );
  }
  if (demoMode) {
    return (
      <span
        className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-xs text-slate-300"
        title={t('engineTooltip')}
      >
        <span aria-hidden="true" className="h-2 w-2 rounded-full bg-teal-400 shadow-[0_0_8px_rgba(45,212,191,0.75)]" />
        <span className="hidden sm:inline">{t('kernelOnline')}</span>
      </span>
    );
  }
  return (
    <Link
      to="/assistant?settings=1"
      className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-xs text-slate-300 transition-colors hover:border-sky-400/50 hover:text-white"
      title={`${t('llmSetupHint')} — ${t('engineTooltip')}`}
    >
      <span aria-hidden="true" className="h-2 w-2 rounded-full bg-teal-400 shadow-[0_0_8px_rgba(45,212,191,0.75)]" />
      <span className="hidden sm:inline">{t('kernelOnline')} ·</span>
      <span className={health.llm_reachable ? 'text-sky-300' : 'text-slate-400'}>
        {health.llm_reachable ? t('llmOnline') : t('llmOffline')}
      </span>
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="ml-0.5 text-slate-400">
        <path
          d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"
          stroke="currentColor"
          strokeWidth="2"
        />
        <path
          d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.77 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"
          stroke="currentColor"
          strokeWidth="1.6"
        />
      </svg>
    </Link>
  );
}

const navClass = ({ isActive }: { isActive: boolean }) =>
  `whitespace-nowrap rounded-lg px-2.5 py-1.5 text-sm font-medium transition-all ${
    isActive
      ? 'bg-gradient-to-b from-sky-500/20 to-indigo-500/15 text-white ring-1 ring-sky-400/35 shadow-sm'
      : 'text-slate-400 hover:bg-white/[0.04] hover:text-slate-100'
  }`;

const PAGE_TITLES: Record<string, StringKey> = {
  '/': 'navOverview',
  '/explorer': 'navExplorer',
  '/compare': 'navCompare',
  '/labs': 'navLabs',
  '/import': 'navImport',
  '/assistant': 'navAssistant',
  '/quality': 'navQuality',
  '/twin': 'navTwin',
  '/privacy': 'navPrivacy',
};

export function Layout({ children }: { children: ReactNode }) {
  const { t, lang, setLang } = useI18n();
  const location = useLocation();
  const appTitle = t('appTitle');
  const [health, setHealth] = useState<HealthResponse | null>(null);

  const healthSeq = useRef(0);
  useEffect(() => {
    const ctrl = new AbortController();
    const load = () => {
      const id = ++healthSeq.current;
      return api
        .healthz(ctrl.signal)
        .then((h) => {
          if (ctrl.signal.aborted || id !== healthSeq.current) return;
          setHealth(h);
        })
        .catch(() => {
          if (!ctrl.signal.aborted && id === healthSeq.current) setHealth(null);
        });
    };
    load();
    const onModeEvent = () => load();
    window.addEventListener('vitalis:research-preview-changed', onModeEvent);
    const id = setInterval(load, 30_000);
    return () => {
      ctrl.abort();
      window.removeEventListener('vitalis:research-preview-changed', onModeEvent);
      clearInterval(id);
    };
  }, []);

  async function handleExitResearchPreview() {
    try {
      await api.setResearchPreview({ enabled: false, acknowledged: false, notice_version: '1.0' });
      window.dispatchEvent(new Event('vitalis:research-preview-changed'));
    } catch {
      // ignore transient error
    }
  }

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
    { to: '/twin', labelKey: 'navTwin' },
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
      <header className="sticky top-0 z-10 border-b border-white/[0.08] bg-[#060911]/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 py-2.5">
          <span className="flex items-center gap-2.5 text-lg font-semibold tracking-tight text-white">
            <BrandMark />
            <span>{appTitle}</span>
          </span>
          <div className="flex items-center gap-3">
            <StatusBadge health={health} />
            <SegmentedControl
              ariaLabel={t('langSwitchLabel')}
              value={lang}
              onChange={setLang}
              options={[
                { value: 'en' as Lang, label: 'EN' },
                { value: 'es' as Lang, label: 'ES' },
              ]}
            />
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
            <span aria-hidden="true" className="mx-1 hidden h-4 w-px bg-white/[0.1] lg:inline-block" />
            {manageItems.map((item) => (
              <NavLink key={item.to} to={item.to} className={navClass}>
                {t(item.labelKey)}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>
      <div className="border-b border-white/[0.06] bg-[#0b1120]/70 px-4 py-1.5 text-center text-xs text-slate-300">
        {t('globalDisclaimer')}
      </div>
      {health?.research_preview_enabled && (
        <div
          role="status"
          className="border-b border-dashed border-amber-400/50 bg-amber-950/35 px-4 py-1.5 text-xs text-amber-100"
        >
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-2 font-medium">
              <span aria-hidden="true">⚗</span>
              <span>
                {t('rpBannerText')}
                {health.llm_models && health.llm_models.length > 0
                  ? ` (${health.llm_models[0]})`
                  : ''}
              </span>
            </span>
            <button
              type="button"
              onClick={() => void handleExitResearchPreview()}
              className="rounded border border-amber-400/50 bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-amber-100 hover:bg-amber-500/25"
            >
              {t('rpReturnStandard')}
            </button>
          </div>
        </div>
      )}
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6">
        {children}
      </main>
    </div>
  );
}
