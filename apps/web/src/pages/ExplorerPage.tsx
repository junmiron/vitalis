import { useEffect, useState } from 'react';
import {
  api,
  type CorrelationRow,
  type MetricBrief,
  type SeriesResponse,
  type TrendRow,
} from '../api/client';
import { EmptyState, ErrorNote, Loading } from '../components/Feedback';
import { TrendChart } from '../components/TrendChart';
import { useI18n } from '../i18n/LanguageProvider';

export function ExplorerPage() {
  const { t, lang } = useI18n();
  const [tab, setTab] = useState<'trends' | 'correlations'>('trends');
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [selected, setSelected] = useState('hr.resting');
  const [windowDays, setWindowDays] = useState(90);
  const [series, setSeries] = useState<SeriesResponse | null>(null);
  const [trend, setTrend] = useState<TrendRow | null>(null);
  const [refEntry, setRefEntry] = useState<{
    title: string;
    summary: string;
    scope_note: string;
    sources: Array<{ title: string; publisher: string; url: string }>;
  } | null>(null);

  const [corrs, setCorrs] = useState<CorrelationRow[]>([]);
  const [pairA, setPairA] = useState('sleep.duration_total');
  const [pairB, setPairB] = useState('hrv.rmssd');
  const [confounder, setConfounder] = useState('');
  const [pairResult, setPairResult] = useState<CorrelationRow | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([api.metrics(ctrl.signal), api.correlations(90, ctrl.signal)])
      .then(([m, c]) => {
        if (ctrl.signal.aborted) return;
        setMetrics(m);
        setCorrs(c);
        setLoading(false);
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Error');
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([
      api.series(selected, windowDays, ctrl.signal),
      api.trend(selected, windowDays, ctrl.signal),
      api.referenceFor(selected, lang, ctrl.signal).catch(() => null),
    ])
      .then(([s, tr, ref]) => {
        if (ctrl.signal.aborted) return;
        setSeries(s);
        setTrend(tr);
        setRefEntry(ref);
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) setError(err instanceof Error ? err.message : 'Error');
      });
    return () => ctrl.abort();
  }, [selected, windowDays, lang]);

  async function runPairCheck() {
    setError(null);
    try {
      const res = await api.correlationPair(pairA, pairB, confounder || undefined, 180);
      setPairResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error');
    }
  }

  if (loading) return <Loading label={t('loading')} />;

  const metricLabel = (m: MetricBrief) => (lang === 'es' ? m.label_es : m.label_en) || m.metric_id;
  const activeBrief = metrics.find((m) => m.metric_id === selected);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold text-white">{t('explorerTitle')}</h1>
        <div className="flex rounded-lg border border-slate-700 p-1 text-sm">
          <button
            type="button"
            onClick={() => setTab('trends')}
            className={`rounded-md px-3 py-1 ${tab === 'trends' ? 'bg-slate-800 text-white' : 'text-slate-400'}`}
          >
            {t('tabTrends')}
          </button>
          <button
            type="button"
            onClick={() => setTab('correlations')}
            className={`rounded-md px-3 py-1 ${tab === 'correlations' ? 'bg-slate-800 text-white' : 'text-slate-400'}`}
          >
            {t('tabAssociations')}
          </button>
        </div>
      </div>

      {error && <ErrorNote message={error} />}

      {tab === 'trends' ? (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              Metric
              <select
                value={selected}
                onChange={(e) => setSelected(e.target.value)}
                className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              >
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {metricLabel(m)} ({m.metric_id})
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              Window (days)
              <select
                value={windowDays}
                onChange={(e) => setWindowDays(Number(e.target.value))}
                className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              >
                {[30, 60, 90, 180, 365].map((d) => (
                  <option key={d} value={d}>
                    {d}d
                  </option>
                ))}
              </select>
            </label>
          </div>

          {series && (series.points?.length ?? 0) > 0 ? (
            <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
              <TrendChart
                points={series.points ?? []}
                label={activeBrief ? metricLabel(activeBrief) : selected}
                unit={series.unit}
              />
              {trend && (
                <div className="mt-4 grid gap-3 border-t border-slate-800 pt-3 text-sm sm:grid-cols-4">
                  <div>
                    <span className="text-xs text-slate-400">Verdict: </span>
                    <span className="font-medium text-white">{trend.verdict}</span>
                  </div>
                  <div>
                    <span className="text-xs text-slate-400">Slope / 30d: </span>
                    <span className="font-medium text-white">
                      {trend.slope_per_30d != null ? trend.slope_per_30d.toFixed(3) : '—'}
                    </span>
                  </div>
                  <div>
                    <span className="text-xs text-slate-400">95% CI: </span>
                    <span className="font-medium text-white">
                      {trend.ci_low != null && trend.ci_high != null
                        ? `[${trend.ci_low.toFixed(2)}, ${trend.ci_high.toFixed(2)}]`
                        : '—'}
                    </span>
                  </div>
                  <div>
                    <span className="text-xs text-slate-400">Hamed-Rao p: </span>
                    <span className="font-medium text-white">
                      {trend.mk_pvalue != null ? trend.mk_pvalue.toFixed(4) : '—'}
                    </span>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <EmptyState message={t('chartNoData')} />
          )}

          {refEntry && (
            <aside className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
              <h2 className="text-sm font-semibold text-white">{t('refDrawerTitle')}</h2>
              <p className="mt-1 text-xs text-slate-400">{t('refDrawerNote')}</p>
              <p className="mt-2 text-sm text-slate-200">{refEntry.summary}</p>
              <ul className="mt-2 space-y-1 text-xs">
                {refEntry.sources.map((src) => (
                  <li key={src.url}>
                    <a
                      href={src.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-indigo-400 underline hover:text-indigo-300"
                    >
                      {src.publisher}: {src.title}
                    </a>
                  </li>
                ))}
              </ul>
            </aside>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          <div className="rounded-lg border border-amber-900/50 bg-amber-950/20 p-3 text-xs text-amber-200">
            {t('corrPolicyNotice')}
          </div>
          <div className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-800 bg-slate-900/40 p-4">
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              Metric A
              <select
                value={pairA}
                onChange={(e) => setPairA(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-white"
              >
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {m.metric_id}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              Metric B
              <select
                value={pairB}
                onChange={(e) => setPairB(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-white"
              >
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {m.metric_id}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              Optional Confounder
              <select
                value={confounder}
                onChange={(e) => setConfounder(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-white"
              >
                <option value="">(none)</option>
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {m.metric_id}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={() => void runPairCheck()}
              className="rounded bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-500"
            >
              Test Pair
            </button>
          </div>

          {pairResult && (
            <div className="rounded-xl border border-slate-700 bg-slate-900/60 p-4 text-sm text-slate-200">
              Observed association between <strong>{pairResult.a_metric}</strong> and{' '}
              <strong>{pairResult.b_metric}</strong>: rho={pairResult.rho}, lag={pairResult.lag_days}d,
              n={pairResult.n_days} ({pairResult.stability}).
            </div>
          )}

          <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/40 p-4">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Pair</th>
                  <th className="py-2 pr-4">Lag (days)</th>
                  <th className="py-2 pr-4">Rho</th>
                  <th className="py-2 pr-4">BH q-value</th>
                  <th className="py-2 pr-4">n_days</th>
                  <th className="py-2">Stability</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {corrs.map((c) => (
                  <tr key={`${c.a_metric}-${c.b_metric}-${c.lag_days}`}>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-200">
                      {c.a_metric} ↔ {c.b_metric}
                    </td>
                    <td className="py-2 pr-4 text-slate-300">{c.lag_days}</td>
                    <td className="py-2 pr-4 text-slate-200">{c.rho.toFixed(3)}</td>
                    <td className="py-2 pr-4 text-slate-300">
                      {c.q_value != null ? c.q_value.toFixed(4) : '—'}
                    </td>
                    <td className="py-2 pr-4 text-slate-300">{c.n_days}</td>
                    <td className="py-2 text-slate-300">{c.stability}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
