import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type MetricBrief, type QualityRow } from '../api/client';
import { EmptyState, ErrorNote, Loading, formatMetricLabel } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

export function QualityPage() {
  const { t, lang } = useI18n();
  const [quality, setQuality] = useState<QualityRow[]>([]);
  const [quarantine, setQuarantine] = useState<Array<Record<string, unknown>>>([]);
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([api.quality(90, ctrl.signal), api.quarantine(ctrl.signal), api.metrics(ctrl.signal)])
      .then(([q, qr, mets]) => {
        if (ctrl.signal.aborted) return;
        setQuality(q);
        setQuarantine(qr);
        setMetrics(mets);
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

  if (loading) return <Loading label={t('loading')} />;
  if (error) return <ErrorNote message={error} />;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-white">{t('qualityTitle')}</h1>

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
        <h2 id="quality-coverage-heading" className="text-base font-medium text-white">
          {t('qualityCoverageTitle')}
        </h2>
        {quality.length === 0 ? (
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
          <div tabIndex={0} className="mt-3 overflow-x-auto">
            <table aria-labelledby="quality-coverage-heading" className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th scope="col" className="py-2 pr-4">
                    {t('colMetric')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colDays')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colCoverage')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colGap')}
                  </th>
                  <th scope="col" className="py-2">
                    {t('colSources')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {quality.map((row) => (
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
                    <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                      {row.n_days}
                    </td>
                    <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-200">
                      {Math.round(row.coverage * 100)}%
                    </td>
                    <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                      {row.longest_gap_days}
                    </td>
                    <td className="py-2 text-xs text-slate-400">{(row.sources ?? []).join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
        <h2 id="quality-quarantine-heading" className="text-base font-medium text-white">
          {t('qualityQuarantineTitle')}
        </h2>
        {quarantine.length === 0 ? (
          <div
            role="status"
            className="mt-3 rounded-lg border border-emerald-900/40 bg-emerald-950/20 px-4 py-3 text-sm text-emerald-200"
          >
            {t('noQuarantineClean')}
          </div>
        ) : (
          <div tabIndex={0} className="mt-3 overflow-x-auto">
            <table aria-labelledby="quality-quarantine-heading" className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th scope="col" className="py-2 pr-4">
                    {t('colSource')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colReason')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colSourceCode')}
                  </th>
                  <th scope="col" className="py-2">
                    {t('colCount')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {quarantine.map((q) => (
                  <tr key={String(q.id)}>
                    <td className="py-2 pr-4 font-mono text-xs whitespace-nowrap text-slate-300">
                      {String(q.source_id)}
                    </td>
                    <td className="py-2 pr-4 text-slate-200">{String(q.reason)}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-400">{String(q.source_code)}</td>
                    <td className="py-2 tabular-nums whitespace-nowrap text-slate-200">{String(q.count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
