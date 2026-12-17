import { useEffect, useState } from 'react';
import { api, type LLMConfigResponse } from '../api/client';
import { useI18n } from '../i18n/LanguageProvider';

interface Props {
  onSaved: (cfg: LLMConfigResponse) => void;
  onClose: () => void;
}

export function LLMSettingsPanel({ onSaved, onClose }: Props) {
  const { t } = useI18n();
  const [baseUrl, setBaseUrl] = useState('http://127.0.0.1:9379/v1');
  const [model, setModel] = useState('medgemma-2-e4b-it');
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [temperature, setTemperature] = useState(0.15);
  const [topK, setTopK] = useState(40);
  const [topP, setTopP] = useState(0.9);
  const [maxTokens, setMaxTokens] = useState(1536);
  const [autoFallback, setAutoFallback] = useState(true);

  const [loading, setLoading] = useState(true);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testNote, setTestNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [saveNote, setSaveNote] = useState<string | null>(null);
  const [errNote, setErrNote] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .llmConfig(ctrl.signal)
      .then((cfg) => {
        if (ctrl.signal.aborted) return;
        setBaseUrl(cfg.base_url);
        setModel(cfg.model);
        setAvailableModels(cfg.available_models ?? []);
        if (cfg.temperature !== undefined) setTemperature(cfg.temperature);
        if (cfg.top_k !== undefined) setTopK(cfg.top_k);
        if (cfg.top_p !== undefined) setTopP(cfg.top_p);
        if (cfg.max_tokens !== undefined) setMaxTokens(cfg.max_tokens);
        if (cfg.auto_fallback_to_first_loaded !== undefined) {
          setAutoFallback(cfg.auto_fallback_to_first_loaded);
        }
        setLoading(false);
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) {
          setErrNote(err instanceof Error ? err.message : 'Failed to load LLM configuration');
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, []);

  async function handleTest() {
    setTesting(true);
    setTestNote(null);
    setErrNote(null);
    try {
      const res = await api.testLlmConfig(baseUrl);
      if (res.reachable) {
        const models = res.models ?? [];
        setAvailableModels(models);
        if (models.length > 0 && (!model || model === 'local-model' || model === 'medgemma-2-e4b-it')) {
          setModel(models[0]);
        }
        setTestNote({
          ok: true,
          text:
            models.length > 0
              ? `${t('llmTestOk')} (${models.length}): ${models.join(', ')}`
              : t('llmNoModelsLoaded'),
        });
      } else {
        setTestNote({
          ok: false,
          text: `${t('llmTestFail')}: ${res.error || res.base_url}`,
        });
      }
    } catch (err) {
      setTestNote({
        ok: false,
        text: `${t('llmTestFail')}: ${err instanceof Error ? err.message : 'Error'}`,
      });
    } finally {
      setTesting(false);
    }
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setSaveNote(null);
    setErrNote(null);
    try {
      const updated = await api.updateLlmConfig({
        base_url: baseUrl,
        model: model.trim() || 'local-model',
        temperature,
        top_p: topP,
        top_k: topK,
        max_tokens: maxTokens,
        auto_fallback_to_first_loaded: autoFallback,
      });
      setAvailableModels(updated.available_models ?? []);
      setSaveNote(t('llmSavedNotice'));
      onSaved(updated);
    } catch (err) {
      setErrNote(err instanceof Error ? err.message : 'Failed to save settings');
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      aria-label={t('llmConfigTitle')}
      className="rounded-xl border border-slate-700 bg-slate-900/70 p-5 space-y-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">{t('llmConfigTitle')}</h2>
          <p className="mt-0.5 text-xs text-slate-400">{t('llmConfigSubtitle')}</p>
        </div>
        <button
          type="button"
          aria-label={t('llmCloseSettings')}
          onClick={onClose}
          className="rounded border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
        >
          ✕
        </button>
      </div>

      {loading ? (
        <div className="text-xs text-slate-400">{t('loading')}</div>
      ) : (
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <label htmlFor="llm-base-url" className="block text-xs font-medium text-slate-300">
                {t('llmBaseUrl')}
              </label>
              <div className="flex gap-2">
                <input
                  id="llm-base-url"
                  type="url"
                  required
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://127.0.0.1:9379/v1"
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                />
                <button
                  type="button"
                  disabled={testing}
                  onClick={() => void handleTest()}
                  className="rounded-lg border border-slate-600 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
                >
                  {testing ? t('llmTesting') : t('llmTestBtn')}
                </button>
              </div>
              <div className="flex flex-wrap gap-1.5 pt-0.5">
                <button
                  type="button"
                  onClick={() => setBaseUrl('http://127.0.0.1:9379/v1')}
                  className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800"
                >
                  {t('llmPresetLiteRt')}
                </button>
                <button
                  type="button"
                  onClick={() => setBaseUrl('http://127.0.0.1:1234/v1')}
                  className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800"
                >
                  LM Studio (:1234)
                </button>
                <button
                  type="button"
                  onClick={() => setBaseUrl('http://127.0.0.1:11434/v1')}
                  className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-slate-800"
                >
                  Ollama (:11434)
                </button>
              </div>
              <p className="text-[11px] leading-relaxed text-slate-400">{t('llmBaseUrlTip')}</p>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="llm-model" className="block text-xs font-medium text-slate-300">
                {t('llmModel')}
              </label>
              {availableModels.length > 0 && (
                <select
                  aria-label={t('llmModel')}
                  value={availableModels.includes(model) ? model : ''}
                  onChange={(e) => {
                    if (e.target.value) setModel(e.target.value);
                  }}
                  className="mb-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                >
                  <option value="">{t('llmCustomModelHint')}</option>
                  {availableModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              )}
              <input
                id="llm-model"
                type="text"
                required
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="local-model"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
              />
              <label className="flex items-center gap-2 pt-0.5 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={autoFallback}
                  onChange={(e) => setAutoFallback(e.target.checked)}
                  className="rounded border-slate-600 bg-slate-950"
                />
                <span>{t('llmAutoFallback')}</span>
              </label>
              <p className="text-[11px] leading-relaxed text-slate-400">{t('llmModelTip')}</p>
            </div>
          </div>

          <div className="grid gap-4 border-t border-slate-800 pt-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs text-slate-300">
                <label htmlFor="llm-temp" className="font-medium">
                  {t('llmTemperature')}
                </label>
                <span className="font-mono tabular-nums text-indigo-300">{temperature.toFixed(2)}</span>
              </div>
              <input
                id="llm-temp"
                type="range"
                min={0}
                max={2}
                step={0.05}
                value={temperature}
                onChange={(e) => setTemperature(Number(e.target.value))}
                className="w-full accent-indigo-500"
              />
              <p className="text-[11px] leading-relaxed text-slate-400">{t('llmTemperatureTip')}</p>
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs text-slate-300">
                <label htmlFor="llm-topk" className="font-medium">
                  {t('llmTopK')}
                </label>
                <span className="font-mono tabular-nums text-indigo-300">{topK}</span>
              </div>
              <input
                id="llm-topk"
                type="range"
                min={0}
                max={100}
                step={1}
                value={topK}
                onChange={(e) => setTopK(Number(e.target.value))}
                className="w-full accent-indigo-500"
              />
              <p className="text-[11px] leading-relaxed text-slate-400">{t('llmTopKTip')}</p>
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs text-slate-300">
                <label htmlFor="llm-topp" className="font-medium">
                  {t('llmTopP')}
                </label>
                <span className="font-mono tabular-nums text-indigo-300">{topP.toFixed(2)}</span>
              </div>
              <input
                id="llm-topp"
                type="range"
                min={0.1}
                max={1}
                step={0.05}
                value={topP}
                onChange={(e) => setTopP(Number(e.target.value))}
                className="w-full accent-indigo-500"
              />
              <p className="text-[11px] leading-relaxed text-slate-400">{t('llmTopPTip')}</p>
            </div>

            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs text-slate-300">
                <label htmlFor="llm-maxtok" className="font-medium">
                  {t('llmMaxTokens')}
                </label>
                <span className="font-mono tabular-nums text-indigo-300">{maxTokens}</span>
              </div>
              <input
                id="llm-maxtok"
                type="range"
                min={256}
                max={4096}
                step={128}
                value={maxTokens}
                onChange={(e) => setMaxTokens(Number(e.target.value))}
                className="w-full accent-indigo-500"
              />
              <p className="text-[11px] leading-relaxed text-slate-400">{t('llmMaxTokensTip')}</p>
            </div>
          </div>

          {testNote && (
            <div
              role="status"
              className={`rounded-lg border px-3 py-2 text-xs ${
                testNote.ok
                  ? 'border-emerald-800/60 bg-emerald-950/30 text-emerald-200'
                  : 'border-amber-800/60 bg-amber-950/30 text-amber-200'
              }`}
            >
              {testNote.text}
            </div>
          )}
          {saveNote && (
            <div
              role="status"
              className="rounded-lg border border-emerald-800/60 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200"
            >
              {saveNote}
            </div>
          )}
          {errNote && (
            <div
              role="alert"
              className="rounded-lg border border-red-800/60 bg-red-950/30 px-3 py-2 text-xs text-red-200"
            >
              {errNote}
            </div>
          )}

          <div className="flex items-center justify-end gap-2">
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {saving ? t('llmSaving') : t('llmSaveBtn')}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
