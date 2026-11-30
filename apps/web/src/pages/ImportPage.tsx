import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type ConnectorInfo, type ImportResponse, type MetricBrief } from '../api/client';
import { EmptyState, ErrorNote, Loading, formatMetricLabel } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';
import { loadDemoWithConfirmation } from '../demo';
import { demoMode } from '../demo/config';

function localDatetimeValue(): string {
  const now = new Date();
  const offsetMs = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offsetMs).toISOString().slice(0, 16);
}

const SOURCE_TITLES: Record<string, { en: string; es: string }> = {
  apple_export: {
    en: 'Apple Health Export (.zip / .xml)',
    es: 'Exportación Apple Health (.zip / .xml)',
  },
  google_export: {
    en: 'Google Takeout / Health Connect (.zip / .json / .csv)',
    es: 'Google Takeout / Health Connect (.zip / .json / .csv)',
  },
  renpho_csv: { en: 'Renpho Scale Export (.csv)', es: 'Exportación Báscula Renpho (.csv)' },
  fhir_bundle: {
    en: 'Local FHIR R4/R5 Bundle (.json / .ndjson)',
    es: 'Bundle FHIR Local (.json / .ndjson)',
  },
};

export function ImportPage() {
  const { t, lang } = useI18n();
  const [connectors, setConnectors] = useState<ConnectorInfo[]>([]);
  const [history, setHistory] = useState<Array<Record<string, unknown>>>([]);
  const [metrics, setMetrics] = useState<MetricBrief[]>([]);
  const [lastReport, setLastReport] = useState<ImportResponse | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [manualMetric, setManualMetric] = useState('weight.kg');
  const [manualValue, setManualValue] = useState('');
  const [manualAt, setManualAt] = useState(localDatetimeValue);
  const [loading, setLoading] = useState(true);
  const [busySource, setBusySource] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function refresh(signal?: AbortSignal) {
    setLoading(true);
    setError(null);
    try {
      const [c, h, m] = await Promise.all([
        api.connectors(signal),
        api.importHistory(signal),
        api.metrics(signal),
      ]);
      if (!signal?.aborted) {
        setConnectors(c);
        setHistory(h);
        setMetrics(m);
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

  async function handleFile(sourceId: string, e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.currentTarget.value = '';
    if (!file) return;
    setBusySource(sourceId);
    setError(null);
    setNotice(null);
    try {
      const res = await api.uploadImport(sourceId, file);
      setLastReport(res);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Import failed');
    } finally {
      setBusySource(null);
    }
  }

  async function handleDemo() {
    setBusySource('demo');
    setError(null);
    setNotice(null);
    try {
      if (!(await loadDemoWithConfirmation())) return;
      setNotice(t('demoLoadedNotice'));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo load failed');
    } finally {
      setBusySource(null);
    }
  }

  async function handleManual(e: React.FormEvent) {
    e.preventDefault();
    const num = Number(manualValue);
    if (!Number.isFinite(num)) {
      setError(t('enterValidNumber'));
      return;
    }
    setBusySource('manual');
    setError(null);
    setNotice(null);
    try {
      await api.manualEntry({
        metric_id: manualMetric,
        value: num,
        observed_at: new Date(manualAt).toISOString(),
      });
      setManualValue('');
      setNotice(t('manualSavedNotice'));
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Manual entry failed');
    } finally {
      setBusySource(null);
    }
  }

  if (demoMode) {
    return (
      <div className="space-y-4">
        <h1 className="text-2xl font-semibold text-white">{t('importTitle')}</h1>
        <div className="rounded-xl border border-slate-800 bg-slate-900/40 p-5 text-sm text-slate-300">
          This public demo is read-only and uses synthetic data. Local file imports and demo reloads are disabled.
        </div>
      </div>
    );
  }

  if (loading && connectors.length === 0) return <Loading label={t('loading')} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t('importTitle')}</h1>
          <p className="mt-1 text-sm text-slate-400">{t('importSubtitle')}</p>
        </div>
        <button
          type="button"
          disabled={busySource !== null}
          onClick={() => void handleDemo()}
          className="rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          {busySource === 'demo' ? t('loadingDemo') : t('loadDemoBtn')}
        </button>
      </div>

      {error && <ErrorNote message={error} />}

      {notice && (
        <div role="status" className="rounded-xl border border-emerald-900/50 bg-emerald-950/20 p-4 text-sm text-emerald-200">
          <p>{notice}</p>
          <div className="mt-2 flex flex-wrap gap-4 text-xs font-medium text-emerald-300">
            <Link to="/" className="hover:underline">
              {t('viewOverviewCta')} →
            </Link>
            <Link to="/quality" className="hover:underline">
              {t('checkQualityCta')} →
            </Link>
            <Link to="/labs" className="hover:underline">
              {t('openLabsCta')} →
            </Link>
          </div>
        </div>
      )}

      {lastReport && (
        <div role="status" className="rounded-xl border border-emerald-900/50 bg-emerald-950/20 p-4 text-sm text-emerald-200">
          <p>
            <strong>{lastReport.input_name}</strong> ({lastReport.source_id}):{' '}
            {lastReport.daily_rows_written} {t('colDailyRows').toLowerCase()},{' '}
            {lastReport.quarantined_count} {t('colQuarantined').toLowerCase()}
            {lastReport.skipped_duplicate_file ? ` (${t('duplicateFileNote')})` : ''}.
          </p>
          <div className="mt-2 flex flex-wrap gap-4 text-xs font-medium text-emerald-300">
            <Link to="/" className="hover:underline">
              {t('viewOverviewCta')} →
            </Link>
            <Link to="/quality" className="hover:underline">
              {t('checkQualityCta')} →
            </Link>
            <Link to="/labs" className="hover:underline">
              {t('openLabsCta')} →
            </Link>
          </div>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        {connectors.map((c) => {
          const title = SOURCE_TITLES[c.source_id]?.[lang] ?? c.source_id;
          return (
            <div key={c.source_id} className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
              <div className="text-sm font-semibold text-white">{title}</div>
              <div className="mt-1 text-xs text-slate-400">
                {c.accepted_extensions.join(', ')} · {t('maxFilePrefix')} {c.max_file_mb} MB
              </div>
              <label className="mt-3 block">
                <span className="sr-only">{title}</span>
                <input
                  type="file"
                  accept={c.accepted_extensions.join(',')}
                  disabled={busySource !== null}
                  onChange={(e) => void handleFile(c.source_id, e)}
                  className="block w-full text-xs text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white"
                />
              </label>
            </div>
          );
        })}
      </div>

      <form onSubmit={(e) => void handleManual(e)} className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
        <h2 className="text-base font-medium text-white">{t('manualTitle')}</h2>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            {t('labelMetric')}
            <select
              value={manualMetric}
              onChange={(e) => setManualMetric(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            >
              {metrics.map((m) => (
                <option key={m.metric_id} value={m.metric_id}>
                  {formatMetricLabel(metrics, m.metric_id, lang)} ({m.ucum_unit})
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            {t('manualValueLabel')}
            <input
              type="number"
              step="any"
              required
              value={manualValue}
              onChange={(e) => setManualValue(e.target.value)}
              className="w-32 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            {t('manualDateTimeLabel')}
            <input
              type="datetime-local"
              value={manualAt}
              onChange={(e) => setManualAt(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
            />
          </label>
          <button
            type="submit"
            disabled={busySource !== null}
            className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {busySource === 'manual' ? t('saving') : t('saveEntryBtn')}
          </button>
        </div>
      </form>

      <section className="rounded-xl border border-slate-800 bg-slate-900/40 p-5">
        <h2 id="import-history-heading" className="text-base font-medium text-white">
          {t('importHistoryTitle')}
        </h2>
        {history.length === 0 ? (
          <EmptyState message={t('noImportHistory')} />
        ) : (
          <div tabIndex={0} className="mt-3 overflow-x-auto">
            <table aria-labelledby="import-history-heading" className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th scope="col" className="py-2 pr-4">
                    {t('colSource')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colFile')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colDailyRows')}
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    {t('colQuarantined')}
                  </th>
                  <th scope="col" className="py-2">
                    {t('colTime')}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {history.map((h) => (
                  <tr key={String(h.import_id)}>
                    <td className="py-2 pr-4 font-mono text-xs whitespace-nowrap text-slate-300">
                      {String(h.source_id)}
                    </td>
                    <td className="py-2 pr-4 text-slate-200">{String(h.input_name)}</td>
                    <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-200">
                      {String(h.daily_rows_written)}
                    </td>
                    <td className="py-2 pr-4 tabular-nums whitespace-nowrap text-slate-300">
                      {String(h.quarantined_count)}
                    </td>
                    <td className="py-2 whitespace-nowrap text-xs text-slate-400">
                      {new Date(String(h.imported_at)).toLocaleString(
                        lang === 'es' ? 'es-ES' : undefined,
                        { dateStyle: 'medium', timeStyle: 'short' },
                      )}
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
