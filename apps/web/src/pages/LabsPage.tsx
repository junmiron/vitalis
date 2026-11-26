import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { EmptyState, ErrorNote, Loading } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

export function LabsPage() {
  const { t, lang } = useI18n();
  const [reviewRows, setReviewRows] = useState<Array<Record<string, unknown>>>([]);
  const [timeline, setTimeline] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function refresh(signal?: AbortSignal) {
    setLoading(true);
    setError(null);
    try {
      const [rev, tl] = await Promise.all([api.labReview('pending', signal), api.labTimeline(signal)]);
      if (!signal?.aborted) {
        setReviewRows(rev);
        setTimeline(tl);
      }
    } catch (err) {
      if (!signal?.aborted) setError(err instanceof Error ? err.message : 'Error');
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }

  useEffect(() => {
    const ctrl = new AbortController();
    void refresh(ctrl.signal);
    return () => ctrl.abort();
  }, []);

  async function handleUpload(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await api.uploadLabPdf(file);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'PDF upload failed');
    } finally {
      setBusy(false);
    }
  }

  async function resolve(id: number, action: 'confirm' | 'reject') {
    setError(null);
    try {
      if (action === 'confirm') await api.confirmLabs({ ids: [id] });
      else await api.rejectLabs({ ids: [id] });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-white">{t('labsTitle')}</h1>
      <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-4 text-xs text-slate-300">
        {t('labsReviewNotice')}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        <label className="block text-sm font-medium text-white">
          {t('labsUploadTitle')}
          <input
            type="file"
            accept=".pdf"
            disabled={busy}
            onChange={(e) => void handleUpload(e.target.files?.[0])}
            className="mt-2 block text-xs text-slate-300 file:mr-3 file:rounded file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white"
          />
        </label>
      </div>

      {error && <ErrorNote message={error} />}
      {loading && <Loading label={t('loading')} />}

      {reviewRows.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
          <h2 className="text-base font-medium text-white">Pending Review ({reviewRows.length})</h2>
          <div className="mt-3 space-y-2">
            {reviewRows.map((row) => (
              <div
                key={String(row.id)}
                className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-sm"
              >
                <div>
                  <div className="font-medium text-white">
                    {String(row.marker_raw)} — {String(row.value_raw)} {String(row.unit_raw)}
                  </div>
                  <div className="text-xs text-slate-400">
                    metric: {String(row.metric_id ?? 'unmapped')} · canonical:{' '}
                    {String(row.value_canonical ?? 'n/a')} {String(row.unit ?? '')} · ref:{' '}
                    {String(row.ref_text ?? 'n/a')}
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => void resolve(Number(row.id), 'confirm')}
                    className="rounded bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-500"
                  >
                    {t('labsConfirm')}
                  </button>
                  <button
                    type="button"
                    onClick={() => void resolve(Number(row.id), 'reject')}
                    className="rounded border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
                  >
                    {t('labsReject')}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        <h2 className="text-base font-medium text-white">Confirmed Lab Records</h2>
        {timeline.length === 0 ? (
          <EmptyState message={t('chartNoData')} />
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Date</th>
                  <th className="py-2 pr-4">Marker</th>
                  <th className="py-2 pr-4">Value</th>
                  <th className="py-2 pr-4">Printed Reference</th>
                  <th className="py-2">Panel</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {timeline.map((r) => (
                  <tr key={String(r.lab_id)}>
                    <td className="py-2 pr-4 text-xs text-slate-400">{String(r.reported_at).slice(0, 10)}</td>
                    <td className="py-2 pr-4 text-slate-200">
                      {String(lang === 'es' ? r.label_es : r.label_en)}
                    </td>
                    <td className="py-2 pr-4 font-medium text-white">
                      {String(r.value)} {String(r.unit)}
                    </td>
                    <td className="py-2 pr-4 text-xs text-slate-400">{String(r.ref_text ?? '—')}</td>
                    <td className="py-2 text-xs text-slate-400">{String(r.panel)}</td>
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
