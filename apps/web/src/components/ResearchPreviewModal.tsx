import { useEffect, useRef, useState } from 'react';
import { useI18n } from '../i18n/LanguageProvider';

interface Props {
  open: boolean;
  llmOnline: boolean | null;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  onOpenSettings: () => void;
}

export function ResearchPreviewModal({
  open,
  llmOnline,
  busy = false,
  onConfirm,
  onCancel,
  onOpenSettings,
}: Props) {
  const { t } = useI18n();
  const [ack1, setAck1] = useState(false);
  const [ack2, setAck2] = useState(false);
  const cancelBtnRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onCancelRef = useRef(onCancel);
  onCancelRef.current = onCancel;

  useEffect(() => {
    if (!open) {
      setAck1(false);
      setAck2(false);
      return;
    }
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    cancelBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCancelRef.current();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('keydown', onKey);
      previousFocusRef.current?.focus();
    };
  }, [open]);

  if (!open) return null;

  const rows = [
    { label: t('rpPurposeLabel'), desc: t('rpPurposeDesc') },
    { label: t('rpLimitationsLabel'), desc: t('rpLimitationsDesc') },
    { label: t('rpNatureLabel'), desc: t('rpNatureDesc') },
    { label: t('rpNoMedicalLabel'), desc: t('rpNoMedicalDesc') },
    { label: t('rpVerifyLabel'), desc: t('rpVerifyDesc') },
  ];

  const canEnable = ack1 && ack2 && !busy;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="rp-modal-title"
        onKeyDown={(e) => {
          if (e.key !== 'Tab') return;
          const focusables = Array.from(
            dialogRef.current?.querySelectorAll<HTMLElement>(
              'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
            ) ?? [],
          );
          if (focusables.length === 0) return;
          const first = focusables[0];
          const last = focusables[focusables.length - 1];
          if (e.shiftKey && document.activeElement === first) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }}
        className="w-full max-w-xl rounded-2xl border border-amber-400/40 bg-[#0b1120] p-6 shadow-2xl space-y-4"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-amber-400/60 bg-amber-500/10 px-2.5 py-0.5 text-[11px] font-medium text-amber-200">
              <span aria-hidden="true">⚗</span>
              <span>{t('modeResearchPreview')}</span>
            </div>
            <h2 id="rp-modal-title" className="mt-2 text-lg font-semibold text-white">
              {t('rpModalTitle')}
            </h2>
            <p className="mt-1 text-xs text-slate-300">{t('rpModalSubtitle')}</p>
          </div>
          <button
            type="button"
            onClick={onCancel}
            aria-label={t('rpCancelBtn')}
            className="rounded-md border border-white/[0.1] px-2 py-1 text-xs text-slate-300 hover:bg-white/[0.06]"
          >
            ✕
          </button>
        </div>

        <ul className="space-y-2 rounded-xl border border-white/[0.08] bg-[#060911]/80 p-3.5 text-xs">
          {rows.map((r) => (
            <li key={r.label} className="leading-relaxed text-slate-300">
              <strong className="text-amber-200">{r.label}:</strong> {r.desc}
            </li>
          ))}
        </ul>

        {llmOnline === false && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
            <span>{t('rpOfflineWarn')}</span>
            <button
              type="button"
              onClick={() => {
                onCancel();
                onOpenSettings();
              }}
              className="rounded border border-amber-400/50 bg-amber-500/15 px-2.5 py-1 text-xs font-medium text-amber-100 hover:bg-amber-500/25"
            >
              {t('llmConfigureBtn')}
            </button>
          </div>
        )}

        <div className="space-y-2 text-xs text-slate-200">
          <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-white/[0.07] bg-white/[0.02] p-2.5">
            <input
              type="checkbox"
              checked={ack1}
              onChange={(e) => setAck1(e.target.checked)}
              className="mt-0.5 rounded border-slate-600 bg-slate-950 accent-amber-400"
            />
            <span>{t('rpCheck1')}</span>
          </label>
          <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-white/[0.07] bg-white/[0.02] p-2.5">
            <input
              type="checkbox"
              checked={ack2}
              onChange={(e) => setAck2(e.target.checked)}
              className="mt-0.5 rounded border-slate-600 bg-slate-950 accent-amber-400"
            />
            <span>{t('rpCheck2')}</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
          <button
            ref={cancelBtnRef}
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-white/[0.15] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-white/[0.08]"
          >
            {t('rpCancelBtn')}
          </button>
          <button
            type="button"
            disabled={!canEnable}
            onClick={onConfirm}
            className="rounded-lg bg-amber-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {t('rpEnableBtn')}
          </button>
        </div>
      </div>
    </div>
  );
}
