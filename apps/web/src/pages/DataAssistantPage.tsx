import { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api, type AssistantChatResponse } from '../api/client';
import { demoMode } from '../demo/config';
import { AssistantChartCard } from '../components/AssistantChartCard';
import { ErrorNote } from '../components/Feedback';
import { LLMSettingsPanel } from '../components/LLMSettingsPanel';
import { ResearchNotebookDrawer } from '../components/ResearchNotebookDrawer';
import { ResearchPreviewCard, type NotebookPinItem } from '../components/ResearchPreviewCard';
import { ResearchPreviewModal } from '../components/ResearchPreviewModal';
import { SegmentedControl } from '../components/SegmentedControl';
import { useI18n } from '../i18n/LanguageProvider';
import type { StringKey } from '../i18n/strings';

const NOTEBOOK_STORAGE_KEY = 'vitalis.research_notebook.v1';

const STAGE_LABEL_KEYS: Record<string, StringKey> = {
  orchestrator: 'phaStageOrchestrator',
  data_science: 'phaStageDataScience',
  domain_expert: 'phaStageDomainExpert',
  reflective_companion: 'phaStageReflective',
  reflection: 'phaStageReflection',
};

function loadSavedNotebook(): NotebookPinItem[] {
  try {
    const raw = window.localStorage.getItem(NOTEBOOK_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as NotebookPinItem[]) : [];
  } catch {
    return [];
  }
}

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  meta?: AssistantChatResponse;
}

type AssistantMode = 'standard' | 'research_preview';

function epistemicBadge(
  label: string,
  t: (k: 'epistemicObserved' | 'epistemicAssociation' | 'epistemicSpeculative' | 'epistemicLiterature' | 'epistemicObservedTip' | 'epistemicAssociationTip' | 'epistemicSpeculativeTip' | 'epistemicLiteratureTip') => string,
) {
  if (label === 'speculative_hypothesis') {
    return {
      text: t('epistemicSpeculative'),
      tip: t('epistemicSpeculativeTip'),
      cls: 'border-dashed border-amber-400/60 bg-amber-500/15 text-amber-200',
    };
  }
  if (label === 'statistical_association') {
    return {
      text: t('epistemicAssociation'),
      tip: t('epistemicAssociationTip'),
      cls: 'border-indigo-400/40 bg-indigo-500/15 text-indigo-200',
    };
  }
  if (label === 'educational_definition') {
    return {
      text: t('epistemicLiterature'),
      tip: t('epistemicLiteratureTip'),
      cls: 'border-white/[0.15] bg-white/[0.04] text-slate-200',
    };
  }
  return {
    text: t('epistemicObserved'),
    tip: t('epistemicObservedTip'),
    cls: 'border-sky-400/40 bg-sky-500/15 text-sky-200',
  };
}

export function DataAssistantPage() {
  const { t, lang } = useI18n();
  const [searchParams] = useSearchParams();
  const [question, setQuestion] = useState('');
  const [windowDays, setWindowDays] = useState(90);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [llmOnline, setLlmOnline] = useState<boolean | null>(null);
  const [researchPreview, setResearchPreview] = useState(false);
  const [consentModalOpen, setConsentModalOpen] = useState(false);
  const [consentBusy, setConsentBusy] = useState(false);
  const [showSettings, setShowSettings] = useState(() => searchParams.get('settings') === '1');
  const [showNotebook, setShowNotebook] = useState(false);
  const [pinnedNotes, setPinnedNotes] = useState<NotebookPinItem[]>(() => loadSavedNotebook());
  const [activeStage, setActiveStage] = useState<{ stage: string; status: string; summary: string } | null>(null);
  const [streamingText, setStreamingText] = useState('');
  const [busy, setBusy] = useState(false);
  const [webGpuOpen, setWebGpuOpen] = useState(false);
  const [webGpuReady, setWebGpuReady] = useState(false);
  const [webGpuBusy, setWebGpuBusy] = useState(false);
  const [webGpuStatus, setWebGpuStatus] = useState<string | null>(null);
  const [hfUriInput, setHfUriInput] = useState('hf://litert-community/medgemma-2-e4b-it-litert-lm');
  const [hfTokenInput, setHfTokenInput] = useState('');
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const researchPreviewRef = useRef(false);
  const healthSyncRef = useRef(0);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (searchParams.get('settings') === '1') {
      setShowSettings(true);
    }
  }, [searchParams]);

  useEffect(() => {
    const ctrl = new AbortController();
    const syncHealth = () => {
      const syncId = ++healthSyncRef.current;
      api
        .healthz(ctrl.signal)
        .then((h) => {
          if (ctrl.signal.aborted || syncId !== healthSyncRef.current) return;
          setLlmOnline(h.llm_reachable ?? false);
          const serverRp = Boolean(h.research_preview_enabled);
          if (researchPreviewRef.current !== serverRp) {
            abortRef.current?.abort();
            abortRef.current = null;
            setBusy(false);
            researchPreviewRef.current = serverRp;
            setResearchPreview(serverRp);
            setMessages([]);
            setStreamingText('');
          }
        })
        .catch(() => {});
    };
    syncHealth();
    window.addEventListener('vitalis:research-preview-changed', syncHealth);
    return () => {
      ctrl.abort();
      window.removeEventListener('vitalis:research-preview-changed', syncHealth);
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    researchPreviewRef.current = researchPreview;
  }, [researchPreview]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
        ? 'auto'
        : 'smooth',
      block: 'end',
    });
  }, [messages.length, streamingText]);

  useEffect(() => {
    try {
      window.localStorage.setItem(NOTEBOOK_STORAGE_KEY, JSON.stringify(pinnedNotes));
    } catch {
      // Ignore storage quota errors cleanly
    }
  }, [pinnedNotes]);

  const pinnedIds = useMemo(() => new Set(pinnedNotes.map((n) => n.id)), [pinnedNotes]);

  const starterPrompts = researchPreview
    ? [t('rpStarter1'), t('rpStarter2'), t('rpStarter3')]
    : [
        t('assistantStarter5'),
        t('assistantStarter1'),
        t('assistantStarter2'),
        t('assistantStarter3'),
        t('assistantStarter4'),
      ];

  async function handleModeChange(next: AssistantMode) {
    if (busy) return;
    if (next === 'research_preview') {
      if (!researchPreview) {
        setConsentModalOpen(true);
      }
      return;
    }
    if (researchPreview) {
      try {
        await api.setResearchPreview({ enabled: false, acknowledged: false, notice_version: '1.0' });
        setResearchPreview(false);
        setMessages([]);
        setStreamingText('');
        setError(null);
        window.dispatchEvent(new Event('vitalis:research-preview-changed'));
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to switch mode');
      }
    }
  }

  async function handleConsentConfirm() {
    setConsentBusy(true);
    setError(null);
    try {
      await api.setResearchPreview({ enabled: true, acknowledged: true, notice_version: '1.0' });
      setResearchPreview(true);
      setConsentModalOpen(false);
      setMessages([]);
      setStreamingText('');
      window.dispatchEvent(new Event('vitalis:research-preview-changed'));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Consent confirmation failed');
    } finally {
      setConsentBusy(false);
    }
  }

  async function submitPrompt(rawText: string) {
    const trimmed = rawText.trim();
    if (trimmed.length < 2 || busy) return;

    const priorHistory = messages.map((m) => ({ role: m.role, content: m.content }));
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: trimmed };
    setMessages((prev) => [...prev, userMsg]);
    setQuestion('');
    setStreamingText('');
    setActiveStage(null);
    setBusy(true);
    setError(null);

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    let accumulated = '';

    try {
      await api.chatStream(
        {
          question: trimmed,
          history: priorHistory,
          window_days: windowDays,
          language: lang,
          research_preview: researchPreview,
        },
        {
          onStage: (ev) => {
            setActiveStage(ev);
          },
          onDelta: (delta) => {
            accumulated += delta;
            setStreamingText(accumulated);
          },
          onDone: (resp) => {
            setMessages((prev) => [
              ...prev,
              { id: `a-${Date.now()}`, role: 'assistant', content: resp.answer, meta: resp },
            ]);
            setStreamingText('');
            setActiveStage(null);
          },
        },
        ctrl.signal,
      );
    } catch (err) {
      if (!ctrl.signal.aborted) {
        setError(err instanceof Error ? err.message : 'Assistant request failed');
      }
    } finally {
      setBusy(false);
      setActiveStage(null);
    }
  }

  function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submitPrompt(question);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void submitPrompt(question);
    }
  }

  return (
    <div className="space-y-5">
      <ResearchPreviewModal
        open={consentModalOpen}
        llmOnline={llmOnline}
        busy={consentBusy}
        onConfirm={() => void handleConsentConfirm()}
        onCancel={() => setConsentModalOpen(false)}
        onOpenSettings={() => setShowSettings(true)}
      />

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t('assistantTitle')}</h1>
          <p className="mt-1 text-sm text-slate-400">{t('assistantSubtitle')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <SegmentedControl<AssistantMode>
            ariaLabel={t('assistantTitle')}
            value={researchPreview ? 'research_preview' : 'standard'}
            onChange={(m) => void handleModeChange(m)}
            options={[
              { value: 'standard', label: t('modeStandard') },
              { value: 'research_preview', label: `⚗ ${t('modeResearchPreview')}` },
            ]}
          />
          {!demoMode && (
            <>
              {llmOnline !== null && (
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${
                    llmOnline
                      ? 'border-emerald-700/60 bg-emerald-950/40 text-emerald-300'
                      : 'border-slate-700 bg-slate-900 text-slate-300'
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`h-2 w-2 rounded-full ${llmOnline ? 'bg-emerald-400' : 'bg-slate-400'}`}
                  />
                  {llmOnline ? t('llmOnline') : t('llmOffline')}
                </span>
              )}
              <button
                type="button"
                aria-expanded={showSettings}
                onClick={() => setShowSettings((prev) => !prev)}
                className="rounded-lg border border-white/[0.1] bg-white/[0.03] px-2.5 py-1 text-xs text-slate-200 hover:border-sky-400/50 hover:text-white"
              >
                {t('llmConfigureBtn')}
              </button>
            </>
          )}
          {(researchPreview || pinnedNotes.length > 0) && (
            <button
              type="button"
              aria-expanded={showNotebook}
              onClick={() => setShowNotebook((prev) => !prev)}
              className="rounded-lg border border-dashed border-amber-400/50 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-500/20"
            >
              ⚗ {t('rpNotebookBtn')} ({pinnedNotes.length})
            </button>
          )}
          <label className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>{t('assistantWindow')}</span>
            <select
              value={windowDays}
              onChange={(e) => setWindowDays(Number(e.target.value))}
              className="rounded-lg border border-white/[0.1] bg-[#0b1120] px-2 py-1 text-xs text-white"
            >
              {[30, 90, 180, 365].map((d) => (
                <option key={d} value={d}>
                  {d}d
                </option>
              ))}
            </select>
          </label>
          {messages.length > 0 && !busy && (
            <button
              type="button"
              onClick={() => {
                setMessages([]);
                setStreamingText('');
                setError(null);
              }}
              className="rounded-lg border border-white/[0.1] px-2.5 py-1 text-xs text-slate-300 hover:bg-white/[0.06]"
            >
              {t('assistantClear')}
            </button>
          )}
        </div>
      </div>

      {showSettings && (
        <LLMSettingsPanel
          onSaved={(cfg) => setLlmOnline(Boolean(cfg.reachable))}
          onClose={() => setShowSettings(false)}
        />
      )}

      {showNotebook && (
        <ResearchNotebookDrawer
          open={showNotebook}
          items={pinnedNotes}
          onRemove={(id) => setPinnedNotes((prev) => prev.filter((item) => item.id !== id))}
          onClear={() => setPinnedNotes([])}
          onClose={() => setShowNotebook(false)}
        />
      )}

      {llmOnline === false && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/[0.08] bg-[#0b1120]/80 p-3 text-xs text-slate-300">
          <span>{demoMode ? t('demoAssistantHint') : researchPreview ? t('rpOfflineWarn') : t('assistantOfflineHint')}</span>
          {demoMode ? (
            <button
              type="button"
              onClick={async () => {
                if (!demoMode) return;
                setWebGpuOpen((prev) => !prev);
                const mod = await window.__VITALIS_DEMO_WEBGPU__?.();
                if (!mod) return;
                const { probeWebGpuSupport, hasOpfsCachedModel } = mod;
                const [probe, cached] = await Promise.all([probeWebGpuSupport(), hasOpfsCachedModel()]);
                if (!probe.supported) {
                  setWebGpuStatus(probe.reason || t('demoWebGpuUnsupported'));
                } else if (cached.cached) {
                  setWebGpuStatus(
                    `WebGPU OK · OPFS ${(cached.sizeBytes / (1024 ** 3)).toFixed(2)} GiB`,
                  );
                } else {
                  setWebGpuStatus('WebGPU + OPFS ready');
                }
              }}
              className="rounded border border-sky-500/40 px-2.5 py-0.5 text-xs text-sky-300 hover:bg-sky-500/10"
            >
              {webGpuReady ? `✓ ${t('demoWebGpuStatusReady')}` : t('demoWebGpuBtn')}
            </button>
          ) : (
            !showSettings && (
              <button
                type="button"
                onClick={() => setShowSettings(true)}
                className="rounded border border-white/[0.15] px-2 py-0.5 text-xs text-sky-300 hover:bg-white/[0.06]"
              >
                {t('llmConfigureBtn')}
              </button>
            )
          )}
        </div>
      )}

      {demoMode && webGpuOpen && (
        <div className="rounded-xl border border-sky-500/30 bg-[#0b1120]/90 p-4 text-xs text-slate-200 space-y-3">
          <p className="text-slate-400">{t('demoWebGpuPrivacyNote')}</p>
          {webGpuStatus && <div className="font-mono text-[11px] text-sky-300">{webGpuStatus}</div>}
          <div className="flex flex-wrap items-center gap-2">
            <label className="rounded-lg border border-white/[0.15] bg-white/[0.04] px-3 py-1.5 cursor-pointer hover:bg-white/[0.08]">
              <span>{t('demoWebGpuLoadFile')}</span>
              <input
                type="file"
                accept=".litertlm"
                disabled={webGpuBusy}
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  e.currentTarget.value = '';
                  if (!file || !demoMode) return;
                  setWebGpuBusy(true);
                  setError(null);
                  try {
                    const mod = await window.__VITALIS_DEMO_WEBGPU__?.();
                    if (!mod) return;
                    const { importLocalModelToOpfs, enableWebGpuFromOpfs } = mod;
                    await importLocalModelToOpfs(file, (loaded, total) => {
                      const pct = total > 0 ? Math.round((loaded / total) * 100) : 0;
                      setWebGpuStatus(`OPFS streaming: ${pct}%`);
                    });
                    setWebGpuStatus('Initializing WebGPU MedGemma 2…');
                    await enableWebGpuFromOpfs();
                    setWebGpuReady(true);
                    setWebGpuStatus(t('demoWebGpuStatusReady'));
                  } catch (err) {
                    setWebGpuReady(false);
                    setError(err instanceof Error ? err.message : 'WebGPU load failed');
                  } finally {
                    setWebGpuBusy(false);
                  }
                }}
                className="sr-only"
              />
            </label>
            <button
              type="button"
              disabled={webGpuBusy}
              onClick={async () => {
                if (!demoMode) return;
                setWebGpuBusy(true);
                try {
                  const mod = await window.__VITALIS_DEMO_WEBGPU__?.();
                  if (!mod) return;
                  await mod.clearOpfsModelCache();
                  setWebGpuReady(false);
                  setWebGpuStatus('OPFS cache cleared');
                } finally {
                  setWebGpuBusy(false);
                }
              }}
              className="rounded-lg border border-white/[0.12] px-2.5 py-1.5 text-slate-300 hover:bg-white/[0.06] disabled:opacity-50"
            >
              {t('demoWebGpuClearCache')}
            </button>
            {webGpuReady && (
              <button
                type="button"
                disabled={webGpuBusy}
                onClick={async () => {
                  if (!demoMode) return;
                  const mod = await window.__VITALIS_DEMO_WEBGPU__?.();
                  if (!mod) return;
                  await mod.disableWebGpuEngine();
                  setWebGpuReady(false);
                  setWebGpuStatus('Tier 0 active');
                }}
                className="rounded-lg border border-amber-500/40 px-2.5 py-1.5 text-amber-200 hover:bg-amber-500/10"
              >
                {t('demoWebGpuDisableBtn')}
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={hfUriInput}
              onChange={(e) => setHfUriInput(e.target.value)}
              disabled={webGpuBusy}
              className="min-w-[240px] flex-1 rounded-lg border border-white/[0.12] bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
            <input
              type="password"
              autoComplete="off"
              placeholder={t('demoWebGpuHfTokenLabel')}
              value={hfTokenInput}
              onChange={(e) => setHfTokenInput(e.target.value)}
              disabled={webGpuBusy}
              className="min-w-[200px] rounded-lg border border-white/[0.12] bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
            <button
              type="button"
              disabled={webGpuBusy || !hfUriInput.trim()}
              onClick={async () => {
                if (!demoMode) return;
                setWebGpuBusy(true);
                setError(null);
                try {
                  const mod = await window.__VITALIS_DEMO_WEBGPU__?.();
                  if (!mod) return;
                  setWebGpuStatus('Loading model from HF URI…');
                  await mod.enableWebGpuFromHf(hfUriInput.trim(), hfTokenInput);
                  setHfTokenInput('');
                  setWebGpuReady(true);
                  setWebGpuStatus(t('demoWebGpuStatusReady'));
                } catch (err) {
                  setWebGpuReady(false);
                  setError(err instanceof Error ? err.message : 'WebGPU HF load failed');
                } finally {
                  setWebGpuBusy(false);
                }
              }}
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {t('demoWebGpuHfLoadBtn')}
            </button>
          </div>
        </div>
      )}

      {error && <ErrorNote message={error} />}

      <div
        role="log"
        aria-live="polite"
        aria-busy={busy}
        className={`max-h-[58vh] space-y-3 overflow-y-auto rounded-xl p-4 ${
          researchPreview
            ? 'border border-dashed border-amber-400/50 bg-amber-950/10'
            : 'glass-card'
        }`}
      >
        {messages.length === 0 && !streamingText && (
          <div className="space-y-3 py-2">
            <p className="text-sm text-slate-400">{t('assistantPlaceholder')}</p>
            <div className="flex flex-wrap gap-2">
              {starterPrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={busy}
                  onClick={() => void submitPrompt(prompt)}
                  className={`rounded-lg border px-3 py-1.5 text-left text-xs disabled:opacity-50 ${
                    researchPreview
                      ? 'border-dashed border-amber-400/40 bg-[#060911]/80 text-amber-100 hover:border-amber-300'
                      : 'border-white/[0.1] bg-[#060911]/70 text-slate-200 hover:border-sky-400/50 hover:text-white'
                  }`}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => {
          const isExp = Boolean(m.meta?.research_preview);
          const badge = m.meta ? epistemicBadge(m.meta.epistemic_label, t) : null;
          return (
            <div
              key={m.id}
              className={`rounded-lg p-3.5 text-sm ${
                m.role === 'user'
                  ? 'ml-3 bg-indigo-950/60 text-indigo-100 sm:ml-8'
                  : isExp
                    ? 'mr-3 border border-dashed border-amber-400/55 bg-[#0b1120]/90 text-slate-200 sm:mr-8'
                    : 'mr-3 border border-white/[0.08] bg-[#060911]/80 text-slate-200 sm:mr-8'
              }`}
            >
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="uppercase tracking-wider text-slate-400">
                  {m.role === 'user' ? t('assistantRoleUser') : t('assistantRoleAssistant')}
                </span>
                {badge && (
                  <span
                    title={badge.tip}
                    className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badge.cls}`}
                  >
                    {badge.text}
                  </span>
                )}
              </div>

              {m.meta?.research_preview_payload ? (
                <ResearchPreviewCard
                  payload={m.meta.research_preview_payload}
                  audit={m.meta.compliance_audit}
                  modelId={m.meta.model_id}
                  pinnedIds={pinnedIds}
                  onRunDataCheck={(nextQ) => void submitPrompt(nextQ)}
                  onPinItem={(item) =>
                    setPinnedNotes((prev) =>
                      prev.some((x) => x.id === item.id) ? prev : [...prev, item],
                    )
                  }
                />
              ) : (
                <p className="whitespace-pre-line">{m.content}</p>
              )}

              {m.meta?.charts && m.meta.charts.length > 0 && (
                <div className="space-y-2">
                  {m.meta.charts.map((chart, idx) => (
                    <AssistantChartCard key={`${m.id}-ch-${idx}`} chart={chart} />
                  ))}
                </div>
              )}

              {m.meta && (
                <details className="mt-2 text-xs text-slate-400">
                  <summary className="cursor-pointer hover:text-slate-200">
                    {t('assistantToolsEvidence')} ({(m.meta.tool_traces?.length ?? 0) + (m.meta.evidence_ids?.length ?? 0)})
                  </summary>
                  <div className="mt-1 space-y-1 pl-2">
                    <div>
                      {m.meta.mode} ({m.meta.model_id})
                    </div>
                    {m.meta.evidence_ids && m.meta.evidence_ids.length > 0 && (
                      <div>
                        {t('evidenceLabel')}: {m.meta.evidence_ids.join(', ')}
                      </div>
                    )}
                    {m.meta.tool_traces && m.meta.tool_traces.length > 0 && (
                      <div>
                        {m.meta.tool_traces
                          .map((tr) => `${String(tr.name)}(${String(tr.summary)})`)
                          .join(' · ')}
                      </div>
                    )}
                  </div>
                </details>
              )}

              {m.meta && !m.meta.research_preview_payload && m.meta.references && m.meta.references.length > 0 && (
                <div className="mt-2 border-t border-white/[0.08] pt-2 text-xs text-slate-400">
                  <span className="font-medium text-slate-300">{t('assistantEducationalLinks')}: </span>
                  {m.meta.references.flatMap((ref) =>
                    ((ref.sources as Array<{ title: string; publisher: string; url: string }>) || []).map(
                      (src) => (
                        <a
                          key={src.url}
                          href={src.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mr-3 text-sky-400 underline hover:text-sky-300"
                        >
                          {src.publisher}: {src.title}
                        </a>
                      ),
                    ),
                  )}
                </div>
              )}

              {m.meta && (
                <div className="mt-2 space-y-1 text-xs text-slate-400">
                  {m.meta.preview_notice && (
                    <div className="rounded border border-dashed border-amber-400/40 bg-amber-950/20 px-2.5 py-1 text-amber-200">
                      {m.meta.preview_notice}
                    </div>
                  )}
                  <div>
                    {m.meta.reliability_warning} {m.meta.medical_disclaimer}
                  </div>
                </div>
              )}
            </div>
          );
        })}

        {busy && activeStage && !streamingText && (
          <div className="mr-3 flex items-center gap-2 rounded-lg border border-sky-400/25 bg-[#060911]/80 px-3.5 py-2 text-xs text-slate-300 sm:mr-8">
            <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-sky-400" />
            <span className="font-medium text-sky-200">
              {STAGE_LABEL_KEYS[activeStage.stage] ? t(STAGE_LABEL_KEYS[activeStage.stage]) : activeStage.stage}
            </span>
            {activeStage.summary && <span className="text-slate-400">· {activeStage.summary}</span>}
          </div>
        )}

        {streamingText && (
          <div
            className={`mr-3 rounded-lg p-3.5 text-sm text-slate-200 sm:mr-8 ${
              researchPreview
                ? 'border border-dashed border-amber-400/55 bg-[#0b1120]/90'
                : 'border border-white/[0.08] bg-[#060911]/80'
            }`}
          >
            {researchPreview && (
              <div className="mb-1 text-[11px] font-medium text-amber-200">
                ⚗ {t('epistemicSpeculative')}
              </div>
            )}
            <p className="whitespace-pre-line">{streamingText}</p>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={handleFormSubmit} className="flex items-end gap-2">
        <label className="sr-only" htmlFor="assistant-input">
          {t('assistantPlaceholder')}
        </label>
        <textarea
          id="assistant-input"
          rows={2}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={t('assistantPlaceholder')}
          disabled={busy}
          className={`flex-1 resize-y rounded-lg border px-3 py-2 text-sm text-white placeholder-slate-400 ${
            researchPreview
              ? 'border-dashed border-amber-400/50 bg-[#0b1120]'
              : 'border-white/[0.12] bg-[#0b1120]'
          }`}
        />
        {busy ? (
          <button
            type="button"
            onClick={() => {
              abortRef.current?.abort();
              abortRef.current = null;
              setStreamingText('');
              setBusy(false);
            }}
            className="rounded-lg border border-white/[0.12] px-4 py-2 text-sm font-medium text-slate-200 hover:bg-white/[0.06]"
          >
            {t('assistantStop')}
          </button>
        ) : (
          <button
            type="submit"
            disabled={question.trim().length < 2}
            className={`rounded-lg px-4 py-2 text-sm font-medium disabled:opacity-50 ${
              researchPreview
                ? 'bg-amber-500 text-slate-950 hover:bg-amber-400'
                : 'bg-indigo-600 text-white hover:bg-indigo-500'
            }`}
          >
            {t('assistantSend')}
          </button>
        )}
      </form>
    </div>
  );
}
