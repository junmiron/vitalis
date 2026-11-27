import { useEffect, useRef, useState } from 'react';
import { api, type AssistantChatResponse } from '../api/client';
import { ErrorNote } from '../components/Feedback';
import { useI18n } from '../i18n/LanguageProvider';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  meta?: AssistantChatResponse;
}

export function DataAssistantPage() {
  const { t, lang } = useI18n();
  const [question, setQuestion] = useState('');
  const [windowDays, setWindowDays] = useState(90);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [llmOnline, setLlmOnline] = useState<boolean | null>(null);
  const [streamingText, setStreamingText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .healthz(ctrl.signal)
      .then((h) => {
        if (!ctrl.signal.aborted) setLlmOnline(h.llm_reachable ?? false);
      })
      .catch(() => {});
    return () => {
      ctrl.abort();
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, streamingText]);

  const starterPrompts = [
    t('assistantStarter1'),
    t('assistantStarter2'),
    t('assistantStarter3'),
    t('assistantStarter4'),
  ];

  async function submitPrompt(rawText: string) {
    const trimmed = rawText.trim();
    if (trimmed.length < 2 || busy) return;

    const priorHistory = messages.map((m) => ({ role: m.role, content: m.content }));
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: trimmed };
    setMessages((prev) => [...prev, userMsg]);
    setQuestion('');
    setStreamingText('');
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
        },
        {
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
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">{t('assistantTitle')}</h1>
          <p className="mt-1 text-sm text-slate-400">{t('assistantSubtitle')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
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
          <label className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>{t('assistantWindow')}</span>
            <select
              value={windowDays}
              onChange={(e) => setWindowDays(Number(e.target.value))}
              className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-white"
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
              className="rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
            >
              {t('assistantClear')}
            </button>
          )}
        </div>
      </div>

      {llmOnline === false && (
        <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-3 text-xs text-slate-300">
          {t('assistantOfflineHint')}
        </div>
      )}

      {error && <ErrorNote message={error} />}

      <div
        role="log"
        aria-live="polite"
        aria-busy={busy}
        className="max-h-[56vh] space-y-3 overflow-y-auto rounded-xl border border-slate-800 bg-slate-900/40 p-4"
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
                  className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-1.5 text-left text-xs text-slate-200 hover:border-indigo-500 hover:text-white disabled:opacity-50"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div
            key={m.id}
            className={`rounded-lg p-3.5 text-sm ${
              m.role === 'user'
                ? 'ml-3 bg-indigo-950/60 text-indigo-100 sm:ml-8'
                : 'mr-3 border border-slate-800 bg-slate-950/80 text-slate-200 sm:mr-8'
            }`}
          >
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-xs uppercase tracking-wider text-slate-400">
              <span>{m.role === 'user' ? t('assistantRoleUser') : t('assistantRoleAssistant')}</span>
              {m.meta && (
                <span>
                  {m.meta.epistemic_label} · {m.meta.mode} ({m.meta.model_id})
                </span>
              )}
            </div>
            <p className="whitespace-pre-line">{m.content}</p>
            {m.meta &&
              ((m.meta.evidence_ids && m.meta.evidence_ids.length > 0) ||
                (m.meta.tool_traces && m.meta.tool_traces.length > 0)) && (
                <details className="mt-2 text-xs text-slate-400">
                  <summary className="cursor-pointer hover:text-slate-200">
                    {t('assistantToolsEvidence')} ({(m.meta.tool_traces?.length ?? 0) + (m.meta.evidence_ids?.length ?? 0)})
                  </summary>
                  <div className="mt-1 space-y-1 pl-2">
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
            {m.meta && m.meta.references && m.meta.references.length > 0 && (
              <div className="mt-2 border-t border-slate-800 pt-2 text-xs text-slate-400">
                <span className="font-medium text-slate-300">{t('assistantEducationalLinks')}: </span>
                {m.meta.references.flatMap((ref) =>
                  ((ref.sources as Array<{ title: string; publisher: string; url: string }>) || []).map(
                    (src) => (
                      <a
                        key={src.url}
                        href={src.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mr-3 text-indigo-400 underline hover:text-indigo-300"
                      >
                        {src.publisher}: {src.title}
                      </a>
                    ),
                  ),
                )}
              </div>
            )}
            {m.meta && (
              <div className="mt-2 text-xs text-slate-400">
                {m.meta.reliability_warning} {m.meta.medical_disclaimer}
              </div>
            )}
          </div>
        ))}

        {streamingText && (
          <div className="mr-3 rounded-lg border border-slate-800 bg-slate-950/80 p-3.5 text-sm text-slate-200 sm:mr-8">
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
          className="flex-1 resize-y rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white placeholder-slate-400"
        />
        {busy ? (
          <button
            type="button"
            onClick={() => {
              abortRef.current?.abort();
              setBusy(false);
            }}
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-800"
          >
            {t('assistantStop')}
          </button>
        ) : (
          <button
            type="submit"
            disabled={question.trim().length < 2}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {t('assistantSend')}
          </button>
        )}
      </form>
    </div>
  );
}
