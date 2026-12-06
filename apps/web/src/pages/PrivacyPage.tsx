import { useEffect, useState } from 'react';
import { api, downloadBlob } from '../api/client';
import { demoMode } from '../demo/config';
import { EmptyState, ErrorNote, Loading } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

export function PrivacyPage() {
  const { t, lang } = useI18n();
  const [events, setEvents] = useState<Array<Record<string, unknown>>>([]);
  const [verify, setVerify] = useState<{ ok: boolean; checked: number; reason: string } | null>(null);
  const [confirmText, setConfirmText] = useState('');
  const [loading, setLoading] = useState(true);
  const [exportBusy, setExportBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function refresh(signal?: AbortSignal) {
    setLoading(true);
    setError(null);
    try {
      const ev = await api.auditEvents(signal);
      if (!signal?.aborted) setEvents(ev);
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

  async function handleDownload(path: string, filename: string, needsCsrf = false) {
    setExportBusy(true);
    setError(null);
    try {
      await downloadBlob(path, filename, needsCsrf);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Export failed');
    } finally {
      setExportBusy(false);
    }
  }

  async function handleVerify() {
    setError(null);
    try {
      const res = await api.verifyAudit();
      setVerify({ ok: res.ok, checked: res.checked, reason: res.reason });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verify failed');
    }
  }

  async function handlePurge() {
    setError(null);
    setNotice(null);
    try {
      await api.purgeAll(confirmText);
      setConfirmText('');
      setNotice(t('purgeSuccessNotice'));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Purge failed');
    }
  }

  if (loading && events.length === 0) return <Loading label={t('loading')} />;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-white">{t('privacyTitle')}</h1>
      {error && <ErrorNote message={error} />}
      {notice && (
        <div role="status" className="rounded-lg border border-emerald-800 bg-emerald-950/30 p-3 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        {!demoMode && (
          <>
            <button
              type="button"
              disabled={exportBusy}
              onClick={() => void handleDownload('/v1/export', 'vitalis-export.zip', true)}
              className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {exportBusy ? t('exporting') : t('exportArchive')}
            </button>
            <button
              type="button"
              disabled={exportBusy}
              onClick={() => void handleDownload('/v1/export/fhir', 'vitalis-fhir-r4.json', true)}
              className="rounded-lg border border-sky-700/70 px-3.5 py-2 text-sm text-sky-200 hover:bg-sky-950/40 disabled:opacity-50"
            >
              {t('exportFhirBtn')}
            </button>
            <button
              type="button"
              disabled={exportBusy}
              onClick={() =>
                void handleDownload(
                  `/v1/report/summary?window_days=90&language=${lang}&format=pdf`,
                  'vitalis-statistical-summary.pdf',
                )
              }
              className="rounded-lg border border-slate-700 px-3.5 py-2 text-sm text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            >
              {t('exportPdf')}
            </button>
            <button
              type="button"
              disabled={exportBusy}
              onClick={() =>
                void handleDownload(
                  `/v1/report/summary?window_days=90&language=${lang}&format=html`,
                  'vitalis-statistical-summary.html',
                )
              }
              className="rounded-lg border border-slate-700 px-3.5 py-2 text-sm text-slate-200 hover:bg-slate-800 disabled:opacity-50"
            >
              {t('exportHtml')}
            </button>
          </>
        )}
        <button
          type="button"
          onClick={() => void handleVerify()}
          className="rounded-lg border border-emerald-700 px-3.5 py-2 text-sm text-emerald-300 hover:bg-emerald-950/40"
        >
          {t('verifyAudit')}
        </button>
      </div>

      {verify && (
        <div role="status" className="rounded-lg border border-slate-700 bg-slate-900/60 p-3 text-sm text-slate-200">
          {t('auditChainLabel')}:{' '}
          <strong>{verify.ok ? t('auditChainValid') : t('auditChainTampered')}</strong> ({verify.checked}{' '}
          {t('eventsCheckedLabel')}
          {verify.reason ? ` — ${verify.reason}` : ''})
        </div>
      )}

      {!demoMode && (
      <section className="rounded-xl border border-red-900/50 bg-red-950/20 p-5">
        <h2 className="text-base font-semibold text-red-200">{t('purgeTitle')}</h2>
        <p id="purge-hint" className="mt-1 text-xs text-red-300">
          {t('purgeConfirmHint')}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <label className="sr-only" htmlFor="purge-confirm">
            {t('purgeConfirmHint')}
          </label>
          <input
            id="purge-confirm"
            aria-describedby="purge-hint"
            type="text"
            value={confirmText}
            onChange={(e) => setConfirmText(e.target.value)}
            placeholder="DELETE ALL DATA"
            className="rounded-lg border border-red-900/60 bg-slate-950 px-3 py-2 text-sm text-white"
          />
          <button
            type="button"
            disabled={confirmText !== 'DELETE ALL DATA'}
            onClick={() => void handlePurge()}
            className="rounded-lg bg-red-700 px-3.5 py-2 text-sm font-medium text-white hover:bg-red-600 disabled:opacity-40"
          >
            {t('purgeBtn')}
          </button>
        </div>
      </section>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
        <h2 id="audit-log-heading" className="text-base font-medium text-white">
          {t('auditLogTitle')}
        </h2>
        {events.length === 0 ? (
          <EmptyState message={t('noAuditEvents')} />
        ) : (
          <div tabIndex={0} className="mt-3 max-h-96 overflow-auto">
            <table aria-labelledby="audit-log-heading" className="w-full text-left text-xs">
              <thead className="sticky top-0 border-b border-slate-800 bg-slate-900 uppercase text-slate-400">
                <tr>
                  <th scope="col" className="py-2 pr-3">
                    {t('colSeq')}
                  </th>
                  <th scope="col" className="py-2 pr-3">
                    {t('colEvent')}
                  </th>
                  <th scope="col" className="py-2 pr-3">
                    {t('colActor')}
                  </th>
                  <th scope="col" className="py-2 pr-3">
                    {t('colEntity')}
                  </th>
                  <th scope="col" className="py-2">
                    {t('colHashPrefix')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {events.map((ev) => (
                  <tr key={String(ev.seq)}>
                    <td className="py-1.5 pr-3 tabular-nums whitespace-nowrap text-slate-400">
                      {String(ev.seq)}
                    </td>
                    <td className="py-1.5 pr-3 font-medium whitespace-nowrap text-slate-200">
                      {String(ev.event_type)}
                    </td>
                    <td className="py-1.5 pr-3 whitespace-nowrap text-slate-300">{String(ev.actor)}</td>
                    <td className="py-1.5 pr-3 text-slate-300">{String(ev.entity)}</td>
                    <td className="py-1.5 font-mono whitespace-nowrap text-slate-400">
                      {String(ev.row_hash).slice(0, 12)}…
                    </td>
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
