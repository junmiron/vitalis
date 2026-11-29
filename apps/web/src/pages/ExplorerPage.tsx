import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  api,
  type CorrelationRow,
  type MetricBrief,
  type SeriesResponse,
  type TrendRow,
} from '../api/client';
import { EmptyState, ErrorNote, Loading, formatMetricLabel } from '../components/Feedback';
import { DualMetricChart } from '../components/DualMetricChart';
import { TrendChart } from '../components/TrendChart';
import { useI18n } from '../i18n/LanguageProvider';
import { formatNumber } from '../lib/format';

type CorrSortKey = 'pair' | 'lag_days' | 'rho' | 'q_value' | 'n_days' | 'stability';

export function ExplorerPage() {
  const { t, lang } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = searchParams.get('tab') === 'correlations' ? 'correlations' : 'trends';
  const initialMetric = searchParams.get('metric') || '';
  const initialWindow = Number(searchParams.get('window') || 90);

  const [tab, setTab] = useState<'trends' | 'correlations'>(initialTab);
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [selected, setSelected] = useState(initialMetric || 'hr.resting');
  const [windowDays, setWindowDays] = useState(
    [30, 60, 90, 180, 365].includes(initialWindow) ? initialWindow : 90,
  );
  const [series, setSeries] = useState<SeriesResponse | null>(null);
  const [seriesLoading, setSeriesLoading] = useState(false);
  const [trend, setTrend] = useState<TrendRow | null>(null);
  const [refEntry, setRefEntry] = useState<{
    title: string;
    summary: string;
    scope_note: string;
    sources: Array<{ title: string; publisher: string; url: string }>;
  } | null>(null);

  const [corrs, setCorrs] = useState<CorrelationRow[]>([]);
  const [corrSort, setCorrSort] = useState<{ key: CorrSortKey; dir: 'asc' | 'desc' }>({
    key: 'rho',
    dir: 'desc',
  });
  const [pairA, setPairA] = useState('sleep.duration_total');
  const [pairB, setPairB] = useState('hrv.rmssd');
  const [confounder, setConfounder] = useState('');
  const [pairBusy, setPairBusy] = useState(false);
  const [pairChecked, setPairChecked] = useState(false);
  const [pairResult, setPairResult] = useState<CorrelationRow | null>(null);
  const pairRequestRef = useRef(0);
  function clearPairResult() {
    pairRequestRef.current += 1;
    setPairResult(null);
    setPairChecked(false);
    setPairBusy(false);
  }
  const [pairSeries, setPairSeries] = useState<{ a: SeriesResponse; b: SeriesResponse } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const urlTab = searchParams.get('tab') === 'correlations' ? 'correlations' : 'trends';
    const urlMetric = searchParams.get('metric');
    if (urlTab !== tab) setTab(urlTab);
    if (urlMetric && urlMetric !== selected) setSelected(urlMetric);
  }, [searchParams, tab, selected]);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([
      api.metrics(ctrl.signal),
      api.correlations(90, ctrl.signal),
      api.quality(90, ctrl.signal).catch(() => []),
    ])
      .then(([m, c, q]) => {
        if (ctrl.signal.aborted) return;
        setMetrics(m);
        setCorrs(c);
        if (!initialMetric && q.length > 0 && !q.some((row) => row.metric_id === 'hr.resting')) {
          setSelected(q[0].metric_id);
        }
        setLoading(false);
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Error');
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [initialMetric]);

  useEffect(() => {
    const ctrl = new AbortController();
    setSeriesLoading(true);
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
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setSeriesLoading(false);
      });
    return () => ctrl.abort();
  }, [selected, windowDays, lang]);

  useEffect(() => {
    if (tab !== 'correlations' || !pairA || !pairB || pairA === pairB) {
      setPairSeries(null);
      return;
    }
    const ctrl = new AbortController();
    Promise.all([
      api.series(pairA, 180, ctrl.signal),
      api.series(pairB, 180, ctrl.signal),
    ])
      .then(([a, b]) => {
        if (!ctrl.signal.aborted) setPairSeries({ a, b });
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setPairSeries(null);
      });
    return () => ctrl.abort();
  }, [tab, pairA, pairB]);

  function updateQuery(nextTab: 'trends' | 'correlations', nextMetric: string, nextWin: number) {
    setSearchParams({ tab: nextTab, metric: nextMetric, window: String(nextWin) }, { replace: true });
  }

  async function runPairCheck(aId = pairA, bId = pairB) {
    if (aId === bId) return;
    const requestId = ++pairRequestRef.current;
    setPairBusy(true);
    setPairChecked(false);
    setPairResult(null);
    setError(null);
    try {
      const res = await api.correlationPair(aId, bId, confounder || undefined, 180);
      if (requestId !== pairRequestRef.current) return;
      setPairResult(res);
      setPairChecked(true);
    } catch (err) {
      if (requestId === pairRequestRef.current) {
        setError(err instanceof Error ? err.message : 'Error');
      }
    } finally {
      if (requestId === pairRequestRef.current) setPairBusy(false);
    }
  }

  const sortedCorrs = useMemo(() => {
    const rows = [...corrs];
    rows.sort((a, b) => {
      const mult = corrSort.dir === 'asc' ? 1 : -1;
      if (corrSort.key === 'pair') {
        return `${a.a_metric}-${a.b_metric}`.localeCompare(`${b.a_metric}-${b.b_metric}`) * mult;
      }
      if (corrSort.key === 'stability') {
        return a.stability.localeCompare(b.stability) * mult;
      }
      if (corrSort.key === 'rho') {
        return (Math.abs(a.rho) - Math.abs(b.rho)) * mult;
      }
      const va = a[corrSort.key] ?? Number.POSITIVE_INFINITY;
      const vb = b[corrSort.key] ?? Number.POSITIVE_INFINITY;
      return (Number(va) - Number(vb)) * mult;
    });
    return rows;
  }, [corrs, corrSort]);

  function toggleCorrSort(key: CorrSortKey) {
    setCorrSort((prev) =>
      prev.key === key ? { key, dir: prev.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'desc' },
    );
  }

  if (loading) return <Loading label={t('loading')} />;

  const metricLabel = (m: MetricBrief) => (lang === 'es' ? m.label_es : m.label_en) || m.metric_id;
  const activeBrief = metrics.find((m) => m.metric_id === selected);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold text-white">{t('explorerTitle')}</h1>
        <div role="tablist" aria-label={t('explorerTitle')} className="flex rounded-lg border border-slate-700 p-1 text-sm">
          <button
            id="tab-trends"
            role="tab"
            type="button"
            aria-selected={tab === 'trends'}
            aria-controls="panel-trends"
            onClick={() => {
              setTab('trends');
              updateQuery('trends', selected, windowDays);
            }}
            className={`rounded-md px-3 py-1 ${tab === 'trends' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'}`}
          >
            {t('tabTrends')}
          </button>
          <button
            id="tab-correlations"
            role="tab"
            type="button"
            aria-selected={tab === 'correlations'}
            aria-controls="panel-correlations"
            onClick={() => {
              setTab('correlations');
              updateQuery('correlations', selected, windowDays);
            }}
            className={`rounded-md px-3 py-1 ${tab === 'correlations' ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-200'}`}
          >
            {t('tabAssociations')}
          </button>
        </div>
      </div>

      {error && <ErrorNote message={error} />}

      {tab === 'trends' ? (
        <div id="panel-trends" role="tabpanel" aria-labelledby="tab-trends" className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              {t('labelMetric')}
              <select
                value={selected}
                onChange={(e) => {
                  const next = e.target.value;
                  setSelected(next);
                  updateQuery('trends', next, windowDays);
                }}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
              >
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {metricLabel(m)} ({m.ucum_unit})
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              {t('labelWindowDays')}
              <select
                value={windowDays}
                onChange={(e) => {
                  const next = Number(e.target.value);
                  setWindowDays(next);
                  updateQuery('trends', selected, next);
                }}
                className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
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
            <div
              className={`glass-card rounded-xl p-5 transition-opacity ${
                seriesLoading ? 'opacity-60' : 'opacity-100'
              }`}
            >
              {seriesLoading && <div className="mb-2 text-xs text-slate-400">{t('loading')}</div>}
              <TrendChart
                points={series.points ?? []}
                label={activeBrief ? metricLabel(activeBrief) : selected}
                unit={series.unit}
              />
              {trend && (
                <div className="mt-4 grid gap-3 border-t border-slate-800 pt-3 text-sm sm:grid-cols-4">
                  <div>
                    <span className="text-xs text-slate-400">{t('labelPattern')}: </span>
                    <span className="inline-block rounded bg-slate-800 px-2 py-0.5 text-xs font-medium text-white">
                      {trend.verdict}
                    </span>
                  </div>
                  <div>
                    <span className="text-xs text-slate-400">{t('labelSlope30d')}: </span>
                    <span className="font-medium tabular-nums text-white">
                      {trend.slope_per_30d != null
                        ? `${formatNumber(trend.slope_per_30d, 3, lang)} ${series.unit}`
                        : '—'}
                    </span>
                  </div>
                  <div>
                    <span className="text-xs text-slate-400">{t('labelCi95')}: </span>
                    <span className="font-medium tabular-nums text-white">
                      {trend.ci_low != null && trend.ci_high != null
                        ? `[${formatNumber(trend.ci_low, 2, lang)}, ${formatNumber(trend.ci_high, 2, lang)}]`
                        : '—'}
                    </span>
                  </div>
                  <div>
                    <span className="text-xs text-slate-400">{t('labelHamedRaoP')}: </span>
                    <span className="font-medium tabular-nums text-white">
                      {trend.mk_pvalue != null ? formatNumber(trend.mk_pvalue, 4, lang) : '-'}
                    </span>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <EmptyState
              message={t('chartNoData')}
              action={
                <Link
                  to="/import"
                  className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-200 hover:bg-slate-800"
                >
                  {t('importFilesCta')}
                </Link>
              }
            />
          )}

          <details className="rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-3 text-xs text-slate-400">
            <summary className="cursor-pointer font-medium text-slate-300 hover:text-white">
              {t('statsLegendTitle')}
            </summary>
            <p className="mt-2 leading-relaxed">{t('statsLegendBody')}</p>
          </details>

          {refEntry && (
            <aside className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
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
        <div
          id="panel-correlations"
          role="tabpanel"
          aria-labelledby="tab-correlations"
          className="space-y-4"
        >
          <div className="rounded-lg border border-amber-900/50 bg-amber-950/20 p-3 text-xs text-amber-200">
            {t('corrPolicyNotice')}
          </div>
          <div className="glass-card flex flex-wrap items-end gap-3 rounded-xl p-5">
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              {t('labelMetricA')}
              <select
                value={pairA}
                onChange={(e) => { clearPairResult(); setPairA(e.target.value); }}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {metricLabel(m)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              {t('labelMetricB')}
              <select
                value={pairB}
                onChange={(e) => { clearPairResult(); setPairB(e.target.value); }}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {metricLabel(m)}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-slate-400">
              {t('labelConfounder')}
              <select
                value={confounder}
                onChange={(e) => { clearPairResult(); setConfounder(e.target.value); }}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                <option value="">{t('noneOption')}</option>
                {metrics.map((m) => (
                  <option key={m.metric_id} value={m.metric_id}>
                    {metricLabel(m)}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              disabled={pairBusy || pairA === pairB}
              onClick={() => void runPairCheck()}
              className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {pairBusy ? t('testingPair') : t('testPairBtn')}
            </button>
          </div>

          {pairA === pairB && (
            <div className="text-xs text-amber-300">{t('pairSameWarning')}</div>
          )}

          {pairChecked && !pairResult && (
            <div role="status" className="rounded-lg border border-slate-700 bg-slate-900/60 p-3 text-xs text-slate-300">
              {t('pairNoOverlap')}
            </div>
          )}

          {pairResult && (
            <div role="status" className="rounded-xl border border-slate-700 bg-slate-900/60 p-4 text-sm text-slate-200">
              {t('pairResultPrefix')} —{' '}
              <strong>{formatMetricLabel(metrics, pairResult.a_metric, lang)}</strong> &{' '}
              <strong>{formatMetricLabel(metrics, pairResult.b_metric, lang)}</strong>: rho=
              {formatNumber(pairResult.rho, 3, lang)}, lag={pairResult.lag_days}d, n={pairResult.n_days} (
              {pairResult.stability}).
            </div>
          )}

          {pairSeries && pairA !== pairB && (
            <DualMetricChart
              seriesA={pairSeries.a}
              seriesB={pairSeries.b}
              labelA={formatMetricLabel(metrics, pairA, lang)}
              labelB={formatMetricLabel(metrics, pairB, lang)}
              lagDays={pairResult?.lag_days}
            />
          )}

          {sortedCorrs.length === 0 ? (
            <EmptyState
              message={t('chartNoData')}
              action={
                <Link
                  to="/import"
                  className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-200 hover:bg-slate-800"
                >
                  {t('importFilesCta')}
                </Link>
              }
            />
          ) : (
            <div tabIndex={0} className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/40 p-5">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                  <tr>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleCorrSort('pair')} className="hover:text-white">
                        {t('colPair')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleCorrSort('lag_days')} className="hover:text-white">
                        {t('colLag')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleCorrSort('rho')} className="hover:text-white">
                        {t('colRho')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleCorrSort('q_value')} className="hover:text-white">
                        {t('colQValue')}
                      </button>
                    </th>
                    <th scope="col" className="py-2 pr-4">
                      <button type="button" onClick={() => toggleCorrSort('n_days')} className="hover:text-white">
                        {t('colDays')}
                      </button>
                    </th>
                    <th scope="col" className="py-2">
                      <button type="button" onClick={() => toggleCorrSort('stability')} className="hover:text-white">
                        {t('colStability')}
                      </button>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {sortedCorrs.map((c) => (
                    <tr
                      key={`${c.a_metric}-${c.b_metric}-${c.lag_days}`}
                      className="hover:bg-slate-800/40"
                    >
                      <td className="py-2 pr-4 text-slate-200">
                        <button
                          type="button"
                          aria-label={`${formatMetricLabel(metrics, c.a_metric, lang)} - ${formatMetricLabel(metrics, c.b_metric, lang)}`}
                          onClick={() => {
                            setPairA(c.a_metric);
                            setPairB(c.b_metric);
                            void runPairCheck(c.a_metric, c.b_metric);
                          }}
                          className="text-left hover:underline"
                        >
                          <span className="font-medium">{formatMetricLabel(metrics, c.a_metric, lang)}</span>
                          <span className="mx-1.5 text-slate-400">↔</span>
                          <span className="font-medium">{formatMetricLabel(metrics, c.b_metric, lang)}</span>
                        </button>
                      </td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">{c.lag_days}</td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-200">{formatNumber(c.rho, 3, lang)}</td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                        {c.q_value != null ? formatNumber(c.q_value, 4, lang) : '-'}
                      </td>
                      <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">{c.n_days}</td>
                      <td className="py-2">
                        <span className="inline-block rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-200">
                          {c.stability}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
