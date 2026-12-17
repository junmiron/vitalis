import { useState } from 'react';
import type { ComplianceAuditOut, ResearchPreviewPayload } from '../api/client';
import { useI18n } from '../i18n/LanguageProvider';
import type { StringKey } from '../i18n/strings';

const STAGE_LABEL_KEYS: Record<string, StringKey> = {
  orchestrator: 'phaStageOrchestrator',
  data_science: 'phaStageDataScience',
  domain_expert: 'phaStageDomainExpert',
  reflective_companion: 'phaStageReflective',
  reflection: 'phaStageReflection',
};

export interface NotebookPinItem {
  id: string;
  kind: 'hypothesis' | 'question';
  category?: string;
  text: string;
  counter?: string;
}

interface Props {
  payload: ResearchPreviewPayload;
  audit?: ComplianceAuditOut | null;
  modelId: string;
  pinnedIds: Set<string>;
  onRunDataCheck: (prompt: string) => void;
  onPinItem: (item: NotebookPinItem) => void;
}

export function ResearchPreviewCard({
  payload,
  audit,
  modelId,
  pinnedIds,
  onRunDataCheck,
  onPinItem,
}: Props) {
  const { t } = useI18n();
  const [showStages, setShowStages] = useState(false);

  return (
    <div className="space-y-3">
      {/* Lane 1: Observed Data (solid sky/slate) */}
      <div className="rounded-lg border border-sky-500/35 bg-[#060911]/85 p-3.5">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <span
            title={t('epistemicObservedTip')}
            className="inline-flex items-center gap-1.5 rounded-full border border-sky-400/40 bg-sky-500/15 px-2.5 py-0.5 text-[11px] font-medium text-sky-200"
          >
            {t('epistemicObserved')}
          </span>
          <span className="font-mono text-[11px] text-slate-400">
            {(payload.observed_evidence_ids ?? []).join(', ')}
          </span>
        </div>
        <p className="whitespace-pre-line text-sm text-slate-100">{payload.observed_summary}</p>
      </div>

      {/* Lane 2: Speculative Hypotheses (dashed amber) */}
      {payload.hypotheses && payload.hypotheses.length > 0 && (
        <div className="rounded-lg border border-dashed border-amber-400/55 bg-amber-950/15 p-3.5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span
              title={t('epistemicSpeculativeTip')}
              className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-amber-400/60 bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-medium text-amber-200"
            >
              <span aria-hidden="true">⚗</span>
              <span>{t('epistemicSpeculative')}</span>
            </span>
            <span className="text-[11px] text-amber-200/80">{t('rpHypothesesTitle')}</span>
          </div>

          <div className="space-y-2.5">
            {payload.hypotheses.map((h, idx) => {
              const pinId = `hyp-${idx}-${h.hypothesis.slice(0, 24)}`;
              const isPinned = pinnedIds.has(pinId);
              return (
                <div
                  key={pinId}
                  className="rounded-lg border border-dashed border-amber-400/35 bg-[#060911]/75 p-3 text-xs space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="rounded border border-amber-400/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">
                      {h.kind}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[10px] text-slate-400">
                        [{(h.supporting_evidence_ids ?? []).join(', ')}]
                      </span>
                      <button
                        type="button"
                        disabled={isPinned}
                        onClick={() =>
                          onPinItem({
                            id: pinId,
                            kind: 'hypothesis',
                            category: h.kind,
                            text: h.hypothesis,
                            counter: h.counter_evidence_or_limits,
                          })
                        }
                        className="rounded border border-white/[0.12] px-2 py-0.5 text-[11px] text-slate-300 hover:bg-white/[0.06] disabled:opacity-50"
                      >
                        {isPinned ? t('rpPinned') : t('rpPinNote')}
                      </button>
                    </div>
                  </div>
                  <p className="text-sm text-amber-50">{h.hypothesis}</p>
                  <p className="text-slate-300">
                    <strong className="text-amber-300/90">{t('rpFalsifierLabel')}:</strong>{' '}
                    {h.counter_evidence_or_limits}
                  </p>
                  <div className="pt-0.5">
                    <button
                      type="button"
                      onClick={() => onRunDataCheck(h.next_data_check)}
                      className="rounded border border-sky-400/35 bg-sky-500/10 px-2 py-0.5 text-[11px] text-sky-200 hover:bg-sky-500/20"
                    >
                      {t('rpNextCheckBtn')}: {h.next_data_check}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Lane 3: General Educational Literature (outlined slate) */}
      {payload.literature_cards && payload.literature_cards.length > 0 && (
        <div className="rounded-lg border border-white/[0.1] bg-[#060911]/70 p-3.5 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span
              title={t('epistemicLiteratureTip')}
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.15] bg-white/[0.04] px-2.5 py-0.5 text-[11px] font-medium text-slate-200"
            >
              {t('epistemicLiterature')}
            </span>
            <span className="text-[11px] text-slate-400">{t('rpLiteratureTitle')}</span>
          </div>
          <div className="grid gap-2 md:grid-cols-2">
            {payload.literature_cards.map((lit) => (
              <div
                key={lit.topic_id}
                className="rounded-lg border border-white/[0.07] bg-white/[0.02] p-2.5 text-xs space-y-1"
              >
                <div className="font-semibold text-white">{lit.title}</div>
                <p className="text-slate-300">{lit.general_concept}</p>
                <ul className="space-y-0.5 pt-1">
                  {(lit.sources ?? []).map((src) => (
                    <li key={src.url}>
                      <a
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-sky-300 underline hover:text-sky-200"
                      >
                        {src.publisher}: {src.title}
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Lane 4: Questions to Research / Ask a Professional */}
      {payload.questions_for_professional && payload.questions_for_professional.length > 0 && (
        <div className="rounded-lg border border-indigo-400/25 bg-indigo-950/15 p-3.5 space-y-2 text-xs">
          <div className="font-semibold text-indigo-200">{t('rpQuestionsTitle')}</div>
          <ul className="space-y-1.5">
            {payload.questions_for_professional.map((q, idx) => {
              const qId = `q-${idx}-${q.slice(0, 24)}`;
              const isPinned = pinnedIds.has(qId);
              return (
                <li key={qId} className="flex items-start justify-between gap-2 text-slate-200">
                  <span>• {q}</span>
                  <button
                    type="button"
                    disabled={isPinned}
                    onClick={() => onPinItem({ id: qId, kind: 'question', text: q })}
                    className="shrink-0 rounded border border-white/[0.12] px-2 py-0.5 text-[11px] text-slate-300 hover:bg-white/[0.06] disabled:opacity-50"
                  >
                    {isPinned ? t('rpPinned') : t('rpPinNote')}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {/* Reflective Data Companion & Data Quality Notes */}
      {payload.reflective_notes && payload.reflective_notes.length > 0 && (
        <div className="rounded-lg border border-teal-400/25 bg-teal-950/15 p-3.5 space-y-1.5 text-xs">
          <div className="font-semibold text-teal-200">{t('rpReflectiveTitle')}</div>
          <ul className="space-y-1 text-slate-200">
            {payload.reflective_notes.map((note, idx) => (
              <li key={`ref-note-${idx}`}>• {note}</li>
            ))}
          </ul>
        </div>
      )}

      {payload.data_quality_notes && payload.data_quality_notes.length > 0 && (
        <div className="rounded-lg border border-white/[0.1] bg-[#060911]/65 p-3.5 space-y-1.5 text-xs">
          <div className="font-semibold text-slate-200">{t('rpDataQualityTitle')}</div>
          <ul className="space-y-1 text-slate-300">
            {payload.data_quality_notes.map((note, idx) => (
              <li key={`dq-note-${idx}`}>• {note}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Live Gate-2 Audit Badge + Collapsible PHA Stage Traces */}
      {audit && (
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-white/[0.08] bg-white/[0.02] px-3 py-1.5 text-[11px] text-slate-300">
            <span className="font-medium text-teal-300">✓ {t('rpAuditVerified')}</span>
            <span>· {audit.checked_numbers} {t('rpNumbersLabel')}</span>
            <span>· {t('rpCausalZero')}</span>
            <span>· {t('rpLocalOnly')} ({modelId})</span>
            {payload.stage_traces && payload.stage_traces.length > 0 && (
              <button
                type="button"
                onClick={() => setShowStages((v) => !v)}
                className="ml-auto rounded border border-white/[0.1] px-1.5 py-0.5 text-[10px] text-slate-300 hover:bg-white/[0.05]"
              >
                {payload.stage_traces.length} stages {showStages ? '▾' : '▸'}
              </button>
            )}
          </div>
          {showStages && payload.stage_traces && payload.stage_traces.length > 0 && (
            <div className="flex flex-wrap gap-1.5 px-1">
              {payload.stage_traces.map((st, idx) => {
                const labelKey = STAGE_LABEL_KEYS[st.stage];
                const label = labelKey ? t(labelKey) : st.stage;
                return (
                  <span
                    key={`${st.stage}-${idx}`}
                    title={st.summary}
                    className="inline-flex items-center gap-1 rounded border border-white/[0.08] bg-[#060911]/80 px-2 py-0.5 text-[10px] text-slate-300"
                  >
                    <span className="text-sky-300">{label}</span>
                    <span className="text-slate-500">({st.mode}, {st.duration_ms}ms)</span>
                  </span>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
