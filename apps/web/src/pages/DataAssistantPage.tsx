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
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [llmOnline, setLlmOnline] = useState<boolean | null>(null);
  const [streamingText, setStreamingText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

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

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 2 || busy) return;

    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: trimmed };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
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
          history: messages.map((m) => ({ role: m.role, content: m.content })),
          window_days: 90,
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
      if (!ctrl.signal.aborted) setError(err instanceof Error ? err.message : 'Assistant request failed');
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold text-white">{t('assistantTitle')}</h1>
        <p className="mt-1 text-sm text-slate-400">{t('assistantSubtitle')}</p>
      </div>

      {llmOnline === false && (
        <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-3 text-xs text-slate-300">
          {t('assistantOfflineHint')}
        </div>
      )}

      {error && <ErrorNote message={error} />}

      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/40 p-4">
        {messages.length === 0 && !streamingText && (
          <p className="text-sm text-slate-500">{t('assistantPlaceholder')}</p>
        )}

        {messages.map((m) => (
          <div
            key={m.id}
            className={`rounded-lg p-3 text-sm ${
              m.role === 'user'
                ? 'ml-8 bg-indigo-950/60 text-indigo-100'
                : 'mr-8 border border-slate-800 bg-slate-950/80 text-slate-200'
            }`}
          >
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11px] uppercase tracking-wider text-slate-400">
              <span>{m.role === 'user' ? 'You' : 'Vitalis Assistant'}</span>
              {m.meta && (
                <span>
                  {m.meta.epistemic_label} · {m.meta.mode} ({m.meta.model_id})
                </span>
              )}
            </div>
            <p className="whitespace-pre-line">{m.content}</p>
            {m.meta && m.meta.evidence_ids && m.meta.evidence_ids.length > 0 && (
              <div className="mt-2 text-xs text-slate-400">
                Evidence IDs: {m.meta.evidence_ids.join(', ')}
              </div>
            )}
            {m.meta && m.meta.tool_traces && m.meta.tool_traces.length > 0 && (
              <div className="mt-1 text-xs text-slate-500">
                Tools: {m.meta.tool_traces.map((tr) => `${String(tr.name)}(${String(tr.summary)})`).join(' · ')}
              </div>
            )}
            {m.meta && m.meta.references && m.meta.references.length > 0 && (
              <div className="mt-2 border-t border-slate-800 pt-2 text-xs text-slate-400">
                <span className="font-medium text-slate-300">Educational links: </span>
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
              <div className="mt-2 text-[11px] text-slate-500">
                {m.meta.reliability_warning} {m.meta.medical_disclaimer}
              </div>
            )}
          </div>
        ))}

        {streamingText && (
          <div className="mr-8 rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-sm text-slate-200">
            <p className="whitespace-pre-line">{streamingText}</p>
          </div>
        )}
      </div>

      <form onSubmit={(e) => void handleSubmit(e)} className="flex gap-2">
        <label className="sr-only" htmlFor="assistant-input">
          {t('assistantPlaceholder')}
        </label>
        <input
          id="assistant-input"
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={t('assistantPlaceholder')}
          disabled={busy}
          className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white placeholder-slate-500"
        />
        <button
          type="submit"
          disabled={busy || question.trim().length < 2}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          {busy ? t('loading') : t('assistantSend')}
        </button>
      </form>
    </div>
  );
}
