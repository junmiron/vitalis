import type { ReactNode } from 'react';
import type { MetricBrief } from '../api/client';
import { useI18n } from '../i18n/LanguageProvider';
import type { Lang } from '../i18n/strings';

export function formatMetricLabel(metrics: MetricBrief[], metricId: string, lang: Lang): string {
  const m = metrics.find((item) => item.metric_id === metricId);
  if (!m) return metricId;
  return (lang === 'es' ? m.label_es : m.label_en) || m.metric_id;
}

export function getMetricUnit(metrics: MetricBrief[], metricId: string): string {
  return metrics.find((item) => item.metric_id === metricId)?.ucum_unit ?? '';
}

export function EmptyState({
  title,
  message,
  action,
}: {
  title?: string;
  message: string;
  action?: ReactNode;
}) {
  return (
    <div className="mt-6 rounded-xl border border-dashed border-slate-700 bg-slate-900/40 px-6 py-10 text-center">
      {title && <h2 className="mb-2 text-base font-semibold text-white">{title}</h2>}
      <p className="mx-auto max-w-xl text-sm text-slate-400">{message}</p>
      {action && <div className="mt-4 flex flex-wrap justify-center gap-3">{action}</div>}
    </div>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <div
      role="alert"
      className="mt-6 flex items-center justify-between gap-4 rounded-xl border border-red-900/50 bg-red-950/30 px-5 py-4"
    >
      <p className="text-sm text-red-200">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 rounded-md border border-red-800 px-3 py-1.5 text-xs font-medium text-red-200 hover:bg-red-900/40"
        >
          {t('retry')}
        </button>
      )}
    </div>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="mt-6 flex items-center justify-center gap-2 py-10 text-sm text-slate-400"
    >
      <span
        aria-hidden="true"
        className="h-3 w-3 animate-spin rounded-full border-2 border-slate-600 border-t-emerald-400"
      />
      <span>{label}</span>
    </div>
  );
}
