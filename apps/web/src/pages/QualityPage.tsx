import { useEffect, useState } from 'react';
import { api, type QualityRow } from '../api/client';
import { EmptyState, ErrorNote, Loading } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

export function QualityPage() {
  const { t } = useI18n();
  const [quality, setQuality] = useState<QualityRow[]>([]);
  const [quarantine, setQuarantine] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([api.quality(90, ctrl.signal), api.quarantine(ctrl.signal)])
      .then(([q, qr]) => {
        if (ctrl.signal.aborted) return;
        setQuality(q);
        setQuarantine(qr);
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

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        <h2 className="text-base font-medium text-white">Metric Coverage (90d window)</h2>
        {quality.length === 0 ? (
          <EmptyState message={t('chartNoData')} />
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Metric</th>
                  <th className="py-2 pr-4">Days</th>
                  <th className="py-2 pr-4">Coverage</th>
                  <th className="py-2 pr-4">Max Gap (days)</th>
                  <th className="py-2">Sources</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {quality.map((row) => (
                  <tr key={row.metric_id}>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-200">{row.metric_id}</td>
                    <td className="py-2 pr-4 text-slate-300">{row.n_days}</td>
                    <td className="py-2 pr-4 text-slate-200">{Math.round(row.coverage * 100)}%</td>
                    <td className="py-2 pr-4 text-slate-300">{row.longest_gap_days}</td>
                    <td className="py-2 text-xs text-slate-400">{(row.sources ?? []).join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        <h2 className="text-base font-medium text-white">Quarantined Unmapped / Malformed Rows</h2>
        {quarantine.length === 0 ? (
          <EmptyState message={t('chartNoData')} />
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Source</th>
                  <th className="py-2 pr-4">Reason</th>
                  <th className="py-2 pr-4">Source Code</th>
                  <th className="py-2">Count</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {quarantine.map((q) => (
                  <tr key={String(q.id)}>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-300">{String(q.source_id)}</td>
                    <td className="py-2 pr-4 text-slate-200">{String(q.reason)}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-400">{String(q.source_code)}</td>
                    <td className="py-2 text-slate-200">{String(q.count)}</td>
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
