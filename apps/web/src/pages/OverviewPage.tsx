import { useEffect, useState } from 'react';
import { api, type OverviewResponse, type SummaryEnvelope } from '../api/client';
import { EmptyState, ErrorNote, Loading } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

export function OverviewPage() {
  const { t, lang } = useI18n();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const [summaryEnv, setSummaryEnv] = useState<SummaryEnvelope | null>(null);
  const [summaryBusy, setSummaryBusy] = useState(false);

  async function loadOverview(signal?: AbortSignal) {
    setLoading(true);
    setError(null);
    try {
      const res = await api.overview(90, signal);
      if (!signal?.aborted) setData(res);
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
      await api.loadDemo();
      await loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo load failed');
    } finally {
      setDemoBusy(false);
    }
  }

  async function handleSummary() {
    setSummaryBusy(true);
    setError(null);
    try {
      const res = await api.summarize(90, lang);
      setSummaryEnv(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Summary failed');
    } finally {
      setSummaryBusy(false);
    }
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
          <button
            type="button"
            disabled={demoBusy}
            onClick={() => void handleDemo()}
            className="rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {demoBusy ? t('loadingDemo') : t('loadDemoBtn')}
          </button>
          <button
            type="button"
            onClick={() => void api.refreshAnalysis(90).then(setData)}
            className="rounded-lg border border-slate-700 px-3.5 py-2 text-sm text-slate-200 hover:bg-slate-800"
          >
            {t('refresh')}
          </button>
        </div>
      </div>

      {error && <ErrorNote message={error} />}

      {isEmpty ? (
        <EmptyState message={t('emptyOverview')} />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statMetrics')}</div>
              <div className="mt-1 text-2xl font-semibold text-white">{data.summary.metrics_analyzed ?? 0}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statTrends')}</div>
              <div className="mt-1 text-2xl font-semibold text-white">{data.summary.trends ?? 0}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statShifts')}</div>
              <div className="mt-1 text-2xl font-semibold text-white">{data.summary.change_points ?? 0}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statCorrs')}</div>
              <div className="mt-1 text-2xl font-semibold text-white">{data.summary.correlations ?? 0}</div>
            </div>
          </div>

          <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-medium text-white">{t('summaryCardTitle')}</h2>
              <button
                type="button"
                disabled={summaryBusy}
                onClick={() => void handleSummary()}
                className="rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {summaryBusy ? t('loading') : t('generateSummary')}
              </button>
            </div>
            {summaryEnv && (
              <div className="mt-4 space-y-4">
                <p className="text-base font-medium text-emerald-300">{summaryEnv.summary.headline}</p>
                <div className="grid gap-3 md:grid-cols-2">
                  {summaryEnv.summary.sections.map((sec, idx) => (
                    <div key={`${sec.category}-${idx}`} className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-sm font-semibold text-white">{sec.title}</h3>
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                          {sec.category}
                        </span>
                      </div>
                      <p className="mt-2 whitespace-pre-line text-sm text-slate-300">{sec.body}</p>
                      <div className="mt-2 text-xs text-slate-500">
                        evidence: {sec.evidence_ids.join(', ')}
                      </div>
                    </div>
                  ))}
                </div>
                <p className="text-xs text-slate-400">
                  {summaryEnv.summary.reliability_warning} ({summaryEnv.summary.mode} · {summaryEnv.model_id})
                </p>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
            <h2 className="text-lg font-medium text-white">{t('statTrends')}</h2>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                  <tr>
                    <th className="py-2 pr-4">Metric</th>
                    <th className="py-2 pr-4">Pattern</th>
                    <th className="py-2 pr-4">Slope / 30d</th>
                    <th className="py-2 pr-4">p-value (Hamed-Rao)</th>
                    <th className="py-2">Coverage</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {(data.trends ?? []).map((row) => (
                    <tr key={row.metric_id}>
                      <td className="py-2 pr-4 font-mono text-xs text-slate-200">{row.metric_id}</td>
                      <td className="py-2 pr-4 text-slate-300">{row.verdict}</td>
                      <td className="py-2 pr-4 text-slate-200">
                        {row.slope_per_30d != null ? row.slope_per_30d.toFixed(3) : '—'}
                      </td>
                      <td className="py-2 pr-4 text-slate-300">
                        {row.mk_pvalue != null ? row.mk_pvalue.toFixed(4) : '—'}
                      </td>
                      <td className="py-2 text-slate-300">{Math.round(row.coverage * 100)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
