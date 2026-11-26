import { useI18n } from '../i18n/LanguageProvider';

export function EmptyState({ message }: { message: string }) {
  return (
    <div className="mt-6 rounded-xl border border-dashed border-slate-700 bg-slate-900/40 px-6 py-10 text-center">
      <p className="text-sm text-slate-400">{message}</p>
    </div>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const { t } = useI18n();
  return (
    <div className="mt-6 flex items-center justify-between gap-4 rounded-xl border border-red-900/50 bg-red-950/30 px-5 py-4">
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
    <div className="mt-6 flex items-center justify-center gap-2 py-10 text-sm text-slate-400">
      <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-600 border-t-emerald-400" />
      {label}
    </div>
  );
}
