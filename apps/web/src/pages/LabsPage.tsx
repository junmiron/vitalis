import { useEffect, useMemo, useState } from 'react';
import { api, type MetricBrief } from '../api/client';
import { EmptyState, ErrorNote, Loading, formatMetricLabel } from '../components/Feedback';
import { demoMode } from '../demo/config';
import { useI18n } from '../i18n/LanguageProvider';

export function LabsPage() {
  const { t, lang } = useI18n();
  const [reviewRows, setReviewRows] = useState<Array<Record<string, unknown>>>([]);
  const [timeline, setTimeline] = useState<Array<Record<string, unknown>>>([]);
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [filterQuery, setFilterQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [useVision, setUseVision] = useState(false);
  const [resolvingIds, setResolvingIds] = useState<Set<number>>(new Set());

  async function refresh(signal?: AbortSignal) {
    setLoading(true);
    setError(null);
    try {
      const [rev, tl, mets] = await Promise.all([
        api.labReview('pending', signal),
        api.labTimeline(signal),
        api.metrics(signal),
      ]);
      if (!signal?.aborted) {
        setReviewRows(rev);
        setTimeline(tl);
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
    void refresh(ctrl.signal);
    return () => ctrl.abort();
  }, []);

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.currentTarget.value = '';
    if (!file) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.uploadLabPdf(file, useVision);
      setNotice(`${res.report_id}: ${res.queued} ${t('labsQueuedSuffix')}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'PDF upload failed');
    } finally {
      setBusy(false);
    }
  }

  async function resolve(id: number, action: 'confirm' | 'reject', metricId?: string) {
    setError(null);
    setResolvingIds((prev) => new Set(prev).add(id));
    try {
      if (action === 'confirm') await api.confirmLabs({ ids: [id], ...(metricId ? { metric_id: metricId } : {}) });
      else await api.rejectLabs({ ids: [id] });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    } finally {
      setResolvingIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }
  }

  const mappedIds = useMemo(
    () =>
      reviewRows
        .filter((r) => typeof r.metric_id === 'string' && r.metric_id && r.value_canonical != null)
        .map((r) => Number(r.id)),
    [reviewRows],
  );

  async function confirmAllMapped() {
    if (mappedIds.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      await api.confirmLabs({ ids: mappedIds });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Batch confirm failed');
    } finally {
      setBusy(false);
    }
  }

  const filteredTimeline = useMemo(() => {
    const q = filterQuery.trim().toLowerCase();
    if (!q) return timeline;
    return timeline.filter((r) => {
      const label = String(lang === 'es' ? r.label_es : r.label_en).toLowerCase();
      const panel = String(r.panel ?? '').toLowerCase();
      return label.includes(q) || panel.includes(q);
    });
  }, [timeline, filterQuery, lang]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-white">{t('labsTitle')}</h1>
      <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-4 text-xs text-slate-300">
        {t('labsReviewNotice')}
      </div>

      {demoMode && (
        <div className="rounded-lg border border-amber-500/35 bg-amber-950/20 p-3 text-xs text-amber-200">
          {t('labsDemoReadOnly')}
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-5 space-y-3">
        <label className="block text-sm font-medium text-white">
          {t('labsUploadTitle')}
          <input
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.webp"
            disabled={busy || demoMode}
            onChange={(e) => void handleUpload(e)}
            className="mt-2 block text-xs text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white disabled:opacity-50"
          />
        </label>
        <label className="flex items-start gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={useVision}
            disabled={busy || demoMode}
            onChange={(e) => setUseVision(e.target.checked)}
            className="mt-0.5 rounded border-slate-600 bg-slate-950 text-indigo-500"
          />
          <span>{t('labsVisionOptIn')}</span>
        </label>
        {useVision && <p className="text-[11px] text-amber-200/90">{t('labsVisionPrivacyNote')}</p>}
        {busy && <p className="mt-2 text-xs text-slate-300">{t('labsParsingPdf')}</p>}
      </div>

      {notice && (
        <div role="status" className="rounded-xl border border-emerald-900/50 bg-emerald-950/20 p-4 text-sm text-emerald-200">
          {notice}
        </div>
      )}
      {error && <ErrorNote message={error} />}
      {loading && <Loading label={t('loading')} />}

      {reviewRows.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-medium text-white">
              {t('labsPendingTitle')} ({reviewRows.length})
            </h2>
            {mappedIds.length > 0 && !demoMode && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void confirmAllMapped()}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {t('labsConfirmAll')} ({mappedIds.length})
              </button>
            )}
          </div>
          <div className="mt-3 space-y-2">
            {reviewRows.map((row) => {
              const id = Number(row.id);
              const isResolving = resolvingIds.has(id);
              const mappedLabel =
                typeof row.metric_id === 'string' && row.metric_id
                  ? formatMetricLabel(metrics, row.metric_id, lang)
                  : t('labsUnmapped');
              return (
                <div
                  key={String(id)}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-sm"
                >
                  <div>
                    <div className="font-medium text-white">
                      {String(row.marker_raw)} — {String(row.value_raw)} {String(row.unit_raw)}
                    </div>
                    <div className="text-xs text-slate-400">
                      {t('labsMetricLabel')}: {mappedLabel} · {t('labsCanonicalLabel')}:{' '}
                      {String(row.value_canonical ?? 'n/a')} {String(row.unit ?? '')} · {t('labsRefLabel')}:{' '}
                      {String(row.ref_text ?? 'n/a')}
                    </div>
                    {!row.metric_id &&
                      Array.isArray(row.suggested_mappings) &&
                      row.suggested_mappings.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="text-slate-400">{t('labsSuggestedMappings')}:</span>
                          {(
                            row.suggested_mappings as Array<{
                              metric_id: string;
                              label: string;
                              score: number;
                            }>
                          ).map((sug) => (
                            <button
                              key={`${id}-${sug.metric_id}`}
                              type="button"
                              disabled={isResolving || busy || demoMode}
                              onClick={() => void resolve(id, 'confirm', sug.metric_id)}
                              className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 text-sky-200 hover:bg-sky-500/20 disabled:opacity-50"
                            >
                              {sug.label} ({Math.round(sug.score * 100)}%)
                            </button>
                          ))}
                        </div>
                      )}
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={isResolving || busy || demoMode}
                      onClick={() => void resolve(id, 'confirm')}
                      className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                    >
                      {t('labsConfirm')}
                    </button>
                    <button
                      type="button"
                      disabled={isResolving || busy || demoMode}
                      onClick={() => void resolve(id, 'reject')}
                      className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                    >
                      {t('labsReject')}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="labs-confirmed-heading" className="text-base font-medium text-white">
            {t('labsConfirmedTitle')}
          </h2>
          {timeline.length > 0 && (
            <input
              type="search"
              aria-label={t('labsFilterPlaceholder')}
              value={filterQuery}
              onChange={(e) => setFilterQuery(e.target.value)}
              placeholder={t('labsFilterPlaceholder')}
              className="w-64 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white placeholder-slate-400"
            />
          )}
        </div>
        {filteredTimeline.length === 0 ? (
          <EmptyState message={t('noLabsConfirmed')} />
        ) : (
          <div tabIndex={0} className="mt-3 overflow-x-auto">
            <table aria-labelledby="labs-confirmed-heading" className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th scope="col" className="py-2 pr-4">
                    {t('colDate')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colMarker')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colValue')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colPrintedRef')}
                  </th>
                  <th scope="col" className="py-2">
                    {t('colPanel')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {filteredTimeline.map((r) => (
                  <tr key={String(r.lab_id)}>
                    <td className="py-2 pr-4 whitespace-nowrap text-xs text-slate-400">
                      {String(r.reported_at).slice(0, 10)}
                    </td>
                    <td className="py-2 pr-4 text-slate-200">
                      {String(lang === 'es' ? r.label_es : r.label_en)}
                    </td>
                    <td className="py-2 pr-4 font-medium tabular-nums whitespace-nowrap text-white">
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
