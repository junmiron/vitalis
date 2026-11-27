import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type MetricBrief, type OverviewResponse, type SummaryEnvelope } from '../api/client';
import { EmptyState, ErrorNote, Loading, formatMetricLabel } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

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
      await api.loadDemo();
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
              className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 transition-colors hover:border-slate-600"
            >
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statMetrics')}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-white">
                {data.summary.metrics_analyzed ?? 0}
              </div>
            </Link>
            <Link
              to="/explorer?tab=trends"
              className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 transition-colors hover:border-slate-600"
            >
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statTrends')}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-white">
                {data.summary.trends ?? 0}
              </div>
            </Link>
            <Link
              to="/explorer?tab=trends"
              className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 transition-colors hover:border-slate-600"
            >
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statShifts')}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-white">
                {data.summary.change_points ?? 0}
              </div>
            </Link>
            <Link
              to="/explorer?tab=correlations"
              className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 transition-colors hover:border-slate-600"
            >
              <div className="text-xs uppercase tracking-wider text-slate-400">{t('statCorrs')}</div>
              <div className="mt-1 text-2xl font-semibold tabular-nums text-white">
                {data.summary.correlations ?? 0}
              </div>
            </Link>
          </div>

          <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-medium text-white">{t('summaryCardTitle')}</h2>
              <button
                type="button"
                disabled={summaryBusy}
                onClick={() => void handleSummary()}
                className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {summaryBusy ? t('loading') : t('generateSummary')}
              </button>
            </div>
            {summaryEnv && (
              <div className="mt-4 space-y-4">
                <p className="text-base font-medium text-sky-300">{summaryEnv.summary.headline}</p>
                <div className="grid gap-3 md:grid-cols-2">
                  {summaryEnv.summary.sections.map((sec, idx) => (
                    <div
                      key={`${sec.category}-${idx}`}
                      className="rounded-lg border border-slate-800 bg-slate-950/60 p-4"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <h3 className="text-sm font-semibold text-white">{sec.title}</h3>
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                          {sec.category}
                        </span>
                      </div>
                      <p className="mt-2 whitespace-pre-line text-sm text-slate-300">{sec.body}</p>
                      <div className="mt-2 text-xs text-slate-400">
                        {t('evidenceLabel')}: {sec.evidence_ids.join(', ')}
                      </div>
                    </div>
                  ))}
                </div>
                <p className="text-xs text-slate-400">
                  {summaryEnv.summary.reliability_warning} ({summaryEnv.summary.mode} ·{' '}
                  {summaryEnv.model_id})
                </p>
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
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
                <tbody className="divide-y divide-slate-800/70">
                  {sortedTrends.map((row) => (
                    <tr key={row.metric_id}>
                      <td className="py-2 pr-4">
                        <Link
                          to={`/explorer?metric=${encodeURIComponent(row.metric_id)}`}
                          className="font-medium text-slate-100 hover:text-indigo-300 hover:underline underline-offset-2"
                        >
                          {formatMetricLabel(metrics, row.metric_id, lang)}
                        </Link>
                        <div className="font-mono text-xs text-slate-400">{row.metric_id}</div>
                      </td>
                      <td className="py-2 pr-4">
                        <span className="inline-block rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-200">
                          {row.verdict}
                        </span>
                      </td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-200">
                        {row.slope_per_30d != null ? row.slope_per_30d.toFixed(3) : '—'}
                      </td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                        {row.mk_pvalue != null ? row.mk_pvalue.toFixed(4) : '—'}
                      </td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                        {Math.round(row.coverage * 100)}%
                      </td>
                      <td className="py-2 whitespace-nowrap text-xs">
                        <Link
                          to={`/compare?metric=${encodeURIComponent(row.metric_id)}`}
                          className="text-indigo-400 hover:text-indigo-300 hover:underline"
                        >
                          {t('compareAction')}
                        </Link>
                      </td>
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
