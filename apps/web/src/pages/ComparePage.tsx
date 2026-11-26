import { useEffect, useState } from 'react';
import { api, type MetricBrief, type PeriodComparisonResponse } from '../api/client';
import { EmptyState, ErrorNote, Loading } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

export function ComparePage() {
  const { t, lang } = useI18n();
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [metricId, setMetricId] = useState('hr.resting');
  const [days, setDays] = useState(30);
  const [data, setData] = useState<PeriodComparisonResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .metrics(ctrl.signal)
      .then((m) => {
        if (!ctrl.signal.aborted) setMetrics(m);
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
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

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-white">{t('compareTitle')}</h1>

      <div className="flex flex-wrap gap-3">
        <label className="flex flex-col gap-1 text-xs text-slate-400">
          Metric
          <select
            value={metricId}
            onChange={(e) => setMetricId(e.target.value)}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
          >
            {metrics.map((m) => (
              <option key={m.metric_id} value={m.metric_id}>
                {(lang === 'es' ? m.label_es : m.label_en) || m.metric_id}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-slate-400">
          {t('compareDaysLabel')}
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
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

      {!loading && data && (data.n_a > 0 || data.n_b > 0) ? (
        <div className="space-y-4">
          <div className="grid gap-4 md:grid-cols-3">
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs text-slate-400">
                Prior Period ({data.period_a_start} – {data.period_a_end})
              </div>
              <div className="mt-2 text-xl font-semibold text-white">
                Median: {data.median_a ?? '—'}
              </div>
              <div className="mt-1 text-xs text-slate-400">
                n={data.n_a} · IQR={data.iqr_a ?? '—'} · Mean={data.mean_a ?? '—'}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs text-slate-400">
                Recent Period ({data.period_b_start} – {data.period_b_end})
              </div>
              <div className="mt-2 text-xl font-semibold text-white">
                Median: {data.median_b ?? '—'}
              </div>
              <div className="mt-1 text-xs text-slate-400">
                n={data.n_b} · IQR={data.iqr_b ?? '—'} · Mean={data.mean_b ?? '—'}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
              <div className="text-xs text-slate-400">Non-Parametric Shift</div>
              <div className="mt-2 text-xl font-semibold text-emerald-300">
                HL Shift: {data.hodges_lehmann_shift ?? '—'}
              </div>
              <div className="mt-1 text-xs text-slate-400">
                Cliff&apos;s delta: {data.cliffs_delta ?? '—'} · MW p={data.mann_whitney_p ?? '—'}
              </div>
            </div>
          </div>

          {data.weekday_profile && data.weekday_profile.length > 0 && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
              <h2 className="text-sm font-semibold text-white">Day-of-Week Distribution</h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-7">
                {data.weekday_profile.map((w) => (
                  <div
                    key={String(w.weekday)}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-center"
                  >
                    <div className="text-xs font-medium text-slate-400">{String(w.weekday)}</div>
                    <div className="mt-1 text-base font-semibold text-white">{String(w.median)}</div>
                    <div className="text-[11px] text-slate-500">
                      IQR {String(w.iqr)} · n={String(w.count)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        !loading && <EmptyState message={t('chartNoData')} />
      )}
    </div>
  );
}
