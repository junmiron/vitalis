import { useI18n } from '../i18n/LanguageProvider';
import type { NotebookPinItem } from './ResearchPreviewCard';

interface Props {
  open: boolean;
  items: NotebookPinItem[];
  onRemove: (id: string) => void;
  onClear: () => void;
  onClose: () => void;
}

export function ResearchNotebookDrawer({ open, items, onRemove, onClear, onClose }: Props) {
  const { t } = useI18n();
  if (!open) return null;

  function handleExportMarkdown() {
    const lines = [
      '# EXPERIMENTAL UNVALIDATED AI HYPOTHESES — NOT MEDICAL ADVICE',
      '',
      '> Generated in Vitalis Experimental AI Research Preview Mode.',
      '> Outputs are unvalidated exploratory notes and may contain hallucinations or errors.',
      '> Verify independently against source records and consult a qualified healthcare professional.',
      '',
    ];
    for (const item of items) {
      if (item.kind === 'hypothesis') {
        lines.push(`## Hypothesis (${item.category ?? 'exploratory'})`);
        lines.push(`- **Idea:** ${item.text}`);
        if (item.counter) lines.push(`- **Why this could be wrong:** ${item.counter}`);
        lines.push('');
      } else {
        lines.push(`- **Question to Research / Ask a Professional:** ${item.text}`);
      }
    }
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `vitalis-research-notes-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <section
      aria-label={t('rpNotebookTitle')}
      className="rounded-xl border border-dashed border-amber-400/50 bg-[#0b1120]/90 p-4 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span aria-hidden="true" className="text-amber-300">⚗</span>
          <h2 className="text-sm font-semibold text-amber-100">{t('rpNotebookTitle')}</h2>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {items.length > 0 && (
            <>
              <button
                type="button"
                onClick={handleExportMarkdown}
                className="rounded border border-amber-400/40 bg-amber-500/15 px-2.5 py-1 text-xs font-medium text-amber-100 hover:bg-amber-500/25"
              >
                {t('rpNotebookExport')}
              </button>
              <button
                type="button"
                onClick={onClear}
                className="rounded border border-white/[0.1] px-2.5 py-1 text-xs text-slate-300 hover:bg-white/[0.06]"
              >
                {t('rpNotebookClear')}
              </button>
            </>
          )}
          <button
            type="button"
            aria-label={t('rpCloseNotebook')}
            onClick={onClose}
            className="rounded border border-white/[0.1] px-2 py-1 text-xs text-slate-300 hover:bg-white/[0.06]"
          >
            ✕
          </button>
        </div>
      </div>

      {items.length === 0 ? (
        <p className="text-xs text-slate-400">{t('rpNotebookEmpty')}</p>
      ) : (
        <ul className="space-y-2 text-xs">
          {items.map((item) => (
            <li
              key={item.id}
              className="flex items-start justify-between gap-3 rounded-lg border border-white/[0.08] bg-[#060911]/70 p-2.5 text-slate-200"
            >
              <div className="space-y-0.5">
                <span className="font-mono text-[10px] uppercase text-amber-300">
                  {item.kind === 'hypothesis' ? item.category : 'question'}
                </span>
                <div>{item.text}</div>
                {item.counter && (
                  <div className="text-slate-400">
                    {t('rpFalsifierLabel')}: {item.counter}
                  </div>
                )}
              </div>
              <button
                type="button"
                aria-label={t('rpRemoveNote')}
                onClick={() => onRemove(item.id)}
                className="shrink-0 rounded border border-white/[0.1] px-1.5 py-0.5 text-[10px] text-slate-400 hover:text-white"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
