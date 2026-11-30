import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type MetricBrief, type OverviewResponse, type SummaryEnvelope } from '../api/client';
import { demoMode } from '../demo/config';
import { EmptyState, ErrorNote, Loading, formatMetricLabel } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';
import { formatNumber } from '../lib/format';
import { loadDemoWithConfirmation } from '../demo';

type TrendSortKey = 'metric_id' | 'verdict' | 'slope_per_30d' | 'mk_pvalue' | 'coverage';

export function OverviewPage() {
  const { t, lang } = useI18n();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshBusy, setRefreshBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const [summaryEnv, setSummaryEnv] = useState<SummaryEnvelope | null>(null);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const [plainMode, setPlainMode] = useState(false);
  const [expandedEvidence, setExpandedEvidence] = useState<string | null>(null);
  const [sort, setSort] = useState<{ key: TrendSortKey; dir: 'asc' | 'desc' }>({
    key: 'mk_pvalue',
    dir: 'asc',
  });

  async function loadOverview(signal?: AbortSignal) {
    setLoading(true);
    setError(null);
    try {
      const [res, mets] = await Promise.all([api.overview(90, signal), api.metrics(signal)]);
      if (!signal?.aborted) {
        setData(res);
        setMetrics(mets);
      }
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : 'Error');
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const ctrl = new AbortController();
    void loadOverview(ctrl.signal);
    return () => ctrl.abort();
  }, []);

  async function handleDemo() {
    setDemoBusy(true);
    setError(null);
    try {
      if (!(await loadDemoWithConfirmation())) return;
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo load failed');
    } finally {
      setDemoBusy(false);
    }
  }

  async function handleRefresh() {
    setRefreshBusy(true);
    setError(null);
    try {
      const res = await api.refreshAnalysis(90);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Refresh failed');
    } finally {
      setRefreshBusy(false);
    }
  }

  async function handleSummary(usePlain = plainMode) {
    setSummaryBusy(true);
    setError(null);
    setExpandedEvidence(null);
    try {
      const res = await api.summarize(90, lang, usePlain);
      setSummaryEnv(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Summary failed');
    } finally {
      setSummaryBusy(false);
    }
  }

  const sortedTrends = useMemo(() => {
    const rows = [...(data?.trends ?? [])];
    rows.sort((a, b) => {
      const mult = sort.dir === 'asc' ? 1 : -1;
      if (sort.key === 'metric_id' || sort.key === 'verdict') {
        return a[sort.key].localeCompare(b[sort.key]) * mult;
      }
      const va = a[sort.key] ?? Number.POSITIVE_INFINITY;
      const vb = b[sort.key] ?? Number.POSITIVE_INFINITY;
      return (Number(va) - Number(vb)) * mult;
    });
    return rows;
  }, [data?.trends, sort]);

  function toggleSort(key: TrendSortKey) {
    setSort((prev) =>
      prev.key === key ? { key, dir: prev.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' },
    );
  }

  if (loading && !data) return <Loading label={t('loading')} />;
  if (error && !data) return <ErrorNote message={error} onRetry={() => void loadOverview()} />;

  const isEmpty = !data || (data.quality?.length ?? 0) === 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t('overviewTitle')}</h1>
          <p className="mt-1 text-sm text-slate-400">{t('overviewSubtitle')}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {!demoMode && (
            <button
              type="button"
              disabled={demoBusy}
              onClick={() => void handleDemo()}
              className="rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {demoBusy ? t('loadingDemo') : t('loadDemoBtn')}
            </button>
          )}
          <button
            type="button"
            disabled={refreshBusy}
            onClick={() => void handleRefresh()}
            className="rounded-lg border border-slate-700 px-3.5 py-2 text-sm text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            {refreshBusy ? t('refreshing') : t('refresh')}
          </button>
        </div>
      </div>

      {error && <ErrorNote message={error} />}

      {isEmpty ? (
        <EmptyState
          title={t('emptyOverviewTitle')}
          message={t('emptyOverview')}
          action={
            <>
              <button
                type="button"
                disabled={demoBusy}
                onClick={() => void handleDemo()}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {demoBusy ? t('loadingDemo') : t('loadDemoBtn')}
              </button>
              <Link
                to="/import"
                className="rounded-lg border border-slate-700 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-800"
              >
                {t('importFilesCta')}
              </Link>
            </>
          }
        />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Link
              to="/quality"
              className="glass-card glass-card-hover relative overflow-hidden rounded-xl p-4"
            >
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-sky-400/80 to-cyan-300/30" />
              <div className="flex items-center justify-between">
                <div className="text-xs font-medium uppercase tracking-wider text-slate-400">{t('statMetrics')}</div>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="text-sky-400">
                  <path d="M4 19V5m5 14V9m5 10V7m5 12V11" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                </svg>
              </div>
              <div className="mt-2 text-3xl font-semibold tracking-tight tabular-nums text-white">
                {data.summary.metrics_analyzed ?? 0}
              </div>
            </Link>
            <Link
              to="/explorer?tab=trends"
              className="glass-card glass-card-hover relative overflow-hidden rounded-xl p-4"
            >
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-indigo-400/80 to-sky-400/30" />
              <div className="flex items-center justify-between">
                <div className="text-xs font-medium uppercase tracking-wider text-slate-400">{t('statTrends')}</div>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="text-indigo-400">
                  <path d="M3 17l6-6 4 4 8-8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </div>
              <div className="mt-2 text-3xl font-semibold tracking-tight tabular-nums text-white">
                {data.summary.trends ?? 0}
              </div>
            </Link>
            <Link
              to="/explorer?tab=trends"
              className="glass-card glass-card-hover relative overflow-hidden rounded-xl p-4"
            >
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-violet-400/80 to-purple-400/30" />
              <div className="flex items-center justify-between">
                <div className="text-xs font-medium uppercase tracking-wider text-slate-400">{t('statShifts')}</div>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="text-violet-400">
                  <path d="M4 16h5l3-8h8" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </div>
              <div className="mt-2 text-3xl font-semibold tracking-tight tabular-nums text-white">
                {data.summary.change_points ?? 0}
              </div>
            </Link>
            <Link
              to="/explorer?tab=correlations"
              className="glass-card glass-card-hover relative overflow-hidden rounded-xl p-4"
            >
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-amber-400/80 to-teal-300/30" />
              <div className="flex items-center justify-between">
                <div className="text-xs font-medium uppercase tracking-wider text-slate-400">{t('statCorrs')}</div>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true" className="text-amber-400">
                  <circle cx="7" cy="15" r="2.5" stroke="currentColor" strokeWidth="1.8" />
                  <circle cx="17" cy="9" r="2.5" stroke="currentColor" strokeWidth="1.8" />
                  <path d="M9.5 13.5l5-3" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
                </svg>
              </div>
              <div className="mt-2 text-3xl font-semibold tracking-tight tabular-nums text-white">
                {data.summary.correlations ?? 0}
              </div>
            </Link>
          </div>

          <section className="glass-card rounded-xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-medium text-white">{t('summaryCardTitle')}</h2>
              <div className="flex flex-wrap items-center gap-2">
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-white/[0.1] bg-white/[0.03] px-2.5 py-1.5 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={plainMode}
                    onChange={(e) => setPlainMode(e.target.checked)}
                    className="rounded border-slate-600 bg-slate-950"
                  />
                  <span>{t('plainLanguageToggle')}</span>
                </label>
                <button
                  type="button"
                  disabled={summaryBusy}
                  onClick={() => void handleSummary(plainMode)}
                  className="rounded-lg bg-gradient-to-r from-sky-600 to-indigo-600 px-3.5 py-2 text-sm font-medium text-white shadow-sm hover:from-sky-500 hover:to-indigo-500 disabled:opacity-50"
                >
                  {summaryBusy ? t('loading') : t('generateSummary')}
                </button>
                <button
                  type="button"
                  disabled={summaryBusy}
                  onClick={() => {
                    setPlainMode(true);
                    void handleSummary(true);
                  }}
                  className="rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/20 disabled:opacity-50"
                >
                  {t('explainSimplyBtn')}
                </button>
                {!demoMode && (
                  <Link
                    to="/assistant?settings=1"
                    className="rounded-lg border border-white/[0.1] bg-white/[0.03] px-3 py-2 text-xs font-medium text-slate-300 hover:border-sky-400/40 hover:text-white"
                  >
                    {t('llmConfigureBtn')}
                  </Link>
                )}
              </div>
            </div>
            {summaryEnv && (
              <div className="mt-4 space-y-4">
                <p className="text-base font-medium text-sky-300">{summaryEnv.summary.headline}</p>
                <div className="grid gap-3 md:grid-cols-2">
                  {summaryEnv.summary.sections.map((sec, idx) => (
                    <div
                      key={`${sec.category}-${idx}`}
                      className="rounded-lg border border-white/[0.07] bg-[#060911]/70 p-4"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-sm font-semibold text-white">{sec.title}</h3>
                        <span className="rounded-md border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 text-xs text-slate-300">
                          {sec.category}
                        </span>
                      </div>
                      <p className="mt-2 whitespace-pre-line text-sm text-slate-300">{sec.body}</p>
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs text-slate-400">
                        <span>{t('evidenceLabel')}:</span>
                        {sec.evidence_ids.map((eid) => {
                          const info = summaryEnv.evidence_details?.[eid];
                          const isOpen = expandedEvidence === `${idx}:${eid}`;
                          return (
                            <button
                              key={eid}
                              type="button"
                              aria-expanded={isOpen}
                              onClick={() =>
                                setExpandedEvidence(isOpen ? null : `${idx}:${eid}`)
                              }
                              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-mono text-[11px] transition-colors ${
                                isOpen
                                  ? 'border-sky-400/50 bg-sky-500/15 text-sky-200'
                                  : 'border-white/[0.1] bg-white/[0.04] text-slate-300 hover:border-sky-400/40 hover:text-white'
                              }`}
                            >
                              <span>{eid}</span>
                              {info && (
                                <span className="font-sans text-slate-400">· {info.title}</span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                      {sec.evidence_ids.map((eid) => {
                        if (expandedEvidence !== `${idx}:${eid}`) return null;
                        const info = summaryEnv.evidence_details?.[eid];
                        if (!info) return null;
                        return (
                          <div
                            key={`${eid}-detail`}
                            className="mt-2 rounded-lg border border-sky-500/30 bg-sky-950/20 p-2.5 text-xs text-slate-200"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-medium text-white">
                                {info.id} ({info.type}): {info.title}
                              </span>
                              <Link
                                to={info.link}
                                className="text-sky-300 underline hover:text-sky-200"
                              >
                                {t('inspectInExplorer')}
                              </Link>
                            </div>
                            <div className="mt-1 tabular-nums text-slate-300">{info.detail}</div>
                          </div>
                        );
                      })}
                    </div>
                  ))}
                </div>
                <p className="text-xs text-slate-400">{t('evidenceWhatIs')}</p>

                {summaryEnv.references && summaryEnv.references.length > 0 && (
                  <div className="rounded-lg border border-white/[0.08] bg-[#060911]/60 p-4 space-y-3">
                    <div>
                      <h3 className="text-sm font-semibold text-white">{t('summaryRefsTitle')}</h3>
                      <p className="mt-0.5 text-xs text-slate-400">{t('summaryRefsSubtitle')}</p>
                    </div>
                    <div className="grid gap-3 md:grid-cols-2">
                      {summaryEnv.references.map((ref) => (
                        <div
                          key={ref.topic_id}
                          className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3 text-xs"
                        >
                          <div className="font-semibold text-slate-100">{ref.title}</div>
                          <p className="mt-1 text-slate-400">{ref.summary}</p>
                          <ul className="mt-2 space-y-1">
                            {ref.sources.map((src) => (
                              <li key={src.url}>
                                <a
                                  href={src.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="inline-flex items-center gap-1.5 text-sky-300 underline hover:text-sky-200"
                                >
                                  <span className="rounded border border-white/[0.1] bg-white/[0.04] px-1.5 py-0.5 text-[10px] no-underline text-slate-300">
                                    {src.publisher}
                                  </span>
                                  <span>{src.title}</span>
                                </a>
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <p className="text-xs text-slate-400">
                  {summaryEnv.summary.reliability_warning} ({summaryEnv.summary.mode} ·{' '}
                  {summaryEnv.model_id})
                </p>
              </div>
            )}
          </section>

          <section className="glass-card rounded-xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="overview-trends-heading" className="text-lg font-medium text-white">
                {t('statTrends')}
              </h2>
            </div>
            <div tabIndex={0} className="mt-3 overflow-x-auto">
              <table aria-labelledby="overview-trends-heading" className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                  <tr>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleSort('metric_id')} className="hover:text-white">
                        {t('colMetric')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleSort('verdict')} className="hover:text-white">
                        {t('colPattern')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button
                        type="button"
                        onClick={() => toggleSort('slope_per_30d')}
                        className="hover:text-white"
                      >
                        {t('colSlope')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleSort('mk_pvalue')} className="hover:text-white">
                        {t('colPValue')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleSort('coverage')} className="hover:text-white">
                        {t('colCoverage')}
                      </button>
                    </th>
                    <th scope="col" className="py-2">
                      {t('colActions')}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.06]">
                  {sortedTrends.map((row) => {
                    const vLow = row.verdict.toLowerCase();
                    const pillCls = vLow.includes('increas') || vLow.includes('up')
                      ? 'border-sky-500/30 bg-sky-500/10 text-sky-200'
                      : vLow.includes('decreas') || vLow.includes('down')
                        ? 'border-amber-500/30 bg-amber-500/10 text-amber-200'
                        : 'border-white/[0.08] bg-white/[0.04] text-slate-300';
                    const slopeGlyph =
                      row.slope_per_30d == null
                        ? ''
                        : row.slope_per_30d > 0
                          ? '↗ '
                          : row.slope_per_30d < 0
                            ? '↘ '
                            : '→ ';
                    const covPct = Math.max(0, Math.min(100, Math.round(row.coverage * 100)));
                    return (
                      <tr key={row.metric_id} className="transition-colors hover:bg-white/[0.025]">
                        <td className="py-2.5 pr-4">
                          <Link
                            to={`/explorer?metric=${encodeURIComponent(row.metric_id)}`}
                            className="font-medium text-slate-100 hover:text-sky-300 hover:underline underline-offset-2"
                          >
                            {formatMetricLabel(metrics, row.metric_id, lang)}
                          </Link>
                          <div className="font-mono text-xs text-slate-400">{row.metric_id}</div>
                        </td>
                        <td className="py-2.5 pr-4">
                          <span className={`inline-block rounded-md border px-2 py-0.5 text-xs ${pillCls}`}>
                            {row.verdict}
                          </span>
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums whitespace-nowrap text-slate-200">
                          {row.slope_per_30d != null ? `${slopeGlyph}${formatNumber(row.slope_per_30d, 3, lang)}` : '-'}
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                          {row.mk_pvalue != null ? formatNumber(row.mk_pvalue, 4, lang) : '-'}
                        </td>
                        <td className="py-2.5 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                          <div className="flex items-center gap-2">
                            <div className="h-1.5 w-14 overflow-hidden rounded-full bg-white/[0.08]" aria-hidden="true">
                              <div
                                className="h-full rounded-full bg-gradient-to-r from-sky-400 to-indigo-400"
                                style={{ width: `${covPct}%` }}
                              />
                            </div>
                            <span>{covPct}%</span>
                          </div>
                        </td>
                        <td className="py-2.5 whitespace-nowrap text-xs">
                          <Link
                            to={`/compare?metric=${encodeURIComponent(row.metric_id)}`}
                            className="text-sky-400 hover:text-sky-300 hover:underline"
                          >
                            {t('compareAction')}
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
