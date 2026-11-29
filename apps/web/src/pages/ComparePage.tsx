import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, type MetricBrief, type PeriodComparisonResponse } from '../api/client';
import { EmptyState, ErrorNote, Loading, formatMetricLabel, getMetricUnit } from '../components/Feedback';
import { CompareCharts } from '../components/CompareCharts';
import { useI18n } from '../i18n/LanguageProvider';
import { formatNumber } from '../lib/format';

export function ComparePage() {
  const { t, lang } = useI18n();
  const fmt = (v: unknown, digits = 2) => formatNumber(v, digits, lang);
  const [searchParams, setSearchParams] = useSearchParams();
  const initialMetric = searchParams.get('metric') || '';

  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [metricId, setMetricId] = useState(initialMetric || 'hr.resting');
  const [days, setDays] = useState(30);
  const [data, setData] = useState<PeriodComparisonResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const urlMetric = searchParams.get('metric');
    if (urlMetric && urlMetric !== metricId) setMetricId(urlMetric);
  }, [searchParams, metricId]);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([api.metrics(ctrl.signal), api.quality(90, ctrl.signal).catch(() => [])])
      .then(([m, q]) => {
        if (ctrl.signal.aborted) return;
        setMetrics(m);
        if (!initialMetric && q.length > 0 && !q.some((row) => row.metric_id === 'hr.resting')) {
          setMetricId(q[0].metric_id);
        }
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Error');
        }
      });
    return () => ctrl.abort();
  }, [initialMetric]);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    setData(null);
    api
      .comparePeriods(metricId, days, ctrl.signal)
      .then((res) => {
        if (!ctrl.signal.aborted) {
          setData(res);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Error');
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [metricId, days]);

  const unit = getMetricUnit(metrics, metricId);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-white">{t('compareTitle')}</h1>

      <div className="flex flex-wrap gap-3">
        <label className="flex flex-col gap-1 text-xs text-slate-400">
          {t('labelMetric')}
          <select
            value={metricId}
            onChange={(e) => {
              const next = e.target.value;
              setMetricId(next);
              setSearchParams({ metric: next }, { replace: true });
            }}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          >
            {metrics.map((m) => (
              <option key={m.metric_id} value={m.metric_id}>
                {(lang === 'es' ? m.label_es : m.label_en) || m.metric_id} ({m.ucum_unit})
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-slate-400">
          {t('compareDaysLabel')}
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          >
            {[14, 30, 60, 90].map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <ErrorNote message={error} />}
      {loading && <Loading label={t('loading')} />}

      {!loading && !error && data && (data.n_a > 0 || data.n_b > 0) ? (
        <div className="space-y-4">
          <div className="grid gap-4 md:grid-cols-3">
            <div className="glass-card relative overflow-hidden rounded-xl p-5">
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-amber-400/80 to-amber-300/20" />
              <div className="text-xs text-slate-400">
                {t('priorPeriod')} ({data.period_a_start} – {data.period_a_end})
              </div>
              <div className="mt-2 text-xl font-semibold tabular-nums text-white">
                {t('medianLabel')}: {fmt(data.median_a)} {unit}
              </div>
              <div className="mt-1 text-xs tabular-nums text-slate-400">
                n={data.n_a} · IQR={fmt(data.iqr_a)} · {t('meanLabel')}={fmt(data.mean_a)} {unit}
              </div>
            </div>
            <div className="glass-card relative overflow-hidden rounded-xl p-5">
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-sky-400/80 to-teal-300/20" />
              <div className="text-xs text-slate-400">
                {t('recentPeriod')} ({data.period_b_start} – {data.period_b_end})
              </div>
              <div className="mt-2 text-xl font-semibold tabular-nums text-white">
                {t('medianLabel')}: {fmt(data.median_b)} {unit}
              </div>
              <div className="mt-1 text-xs tabular-nums text-slate-400">
                n={data.n_b} · IQR={fmt(data.iqr_b)} · {t('meanLabel')}={fmt(data.mean_b)} {unit}
              </div>
            </div>
            <div className="glass-card relative overflow-hidden rounded-xl p-5">
              <span aria-hidden="true" className="absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-violet-400/80 to-indigo-400/20" />
              <div className="text-xs text-slate-400">{t('nonParametricShift')}</div>
              <div className="mt-2 text-xl font-semibold tabular-nums text-sky-300">
                {t('hlShiftLabel')}: {fmt(data.hodges_lehmann_shift)} {unit}
              </div>
              <div className="mt-1 text-xs tabular-nums text-slate-400">
                {t('cliffsDeltaLabel')}: {fmt(data.cliffs_delta, 3)} · MW p={fmt(data.mann_whitney_p, 4)}
              </div>
            </div>
          </div>

          <CompareCharts
            data={data}
            metricLabel={formatMetricLabel(metrics, metricId, lang)}
            unit={unit}
            days={days}
          />

          {data.weekday_profile && data.weekday_profile.length > 0 && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
              <h2 className="text-sm font-semibold text-white">{t('weekdayTitle')}</h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-7">
                {data.weekday_profile.map((w) => (
                  <div
                    key={String(w.weekday)}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-center"
                  >
                    <div className="text-xs font-medium text-slate-400">{String(w.weekday)}</div>
                    <div className="mt-1 text-base font-semibold tabular-nums text-white">
                      {fmt(w.median)}
                    </div>
                    <div className="text-xs tabular-nums text-slate-400">
                      IQR {fmt(w.iqr)} · n={String(w.count)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        !loading && (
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
        )
      )}
    </div>
  );
}
