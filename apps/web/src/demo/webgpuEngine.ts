import rulesData from '../../../../data/compliance-rules.json';
import type { AssistantChatRequest, AssistantChatResponse } from '../api/client';
import { answerDemoQuestionLocally } from './localTools';
import { createPolicyEngine, type ComplianceRules } from './policy';
import type { WorkerRequest, WorkerResponse } from './webgpuWorker';

const OPFS_MODEL_FILE = 'medgemma-2-e4b.litertlm';
const MIN_FREE_OPFS_BYTES = 6 * 1024 * 1024 * 1024; // 6 GiB
const STREAM_CHUNK_BYTES = 4 * 1024 * 1024; // 4 MiB

const policy = createPolicyEngine(rulesData as ComplianceRules);

export interface WebGpuProbeResult {
  supported: boolean;
  crossOriginIsolated: boolean;
  hasWebGpu: boolean;
  shaderF16: boolean;
  maxBufferSize: number;
  hasOpfs: boolean;
  freeBytes: number | null;
  reason?: string;
}

// Volatile memory only: NEVER written to localStorage, sessionStorage, or cookies.
let volatileHfToken: string | null = null;
let worker: Worker | null = null;
let engineReady = false;

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', () => {
    volatileHfToken = null;
    worker?.terminate();
    worker = null;
  });
}

export function setVolatileHfToken(token: string | null): void {
  volatileHfToken = token && token.trim() ? token.trim() : null;
}

export function isWebGpuEngineReady(): boolean {
  return engineReady;
}

export function stripReasoningTags(text: string): string {
  return (text || '')
    .replace(/<(?:think|thought|reasoning)>[\s\S]*?<\/(?:think|thought|reasoning)>/gi, '')
    .replace(/<\|thought\|>[\s\S]*?<\|\/thought\|>/gi, '')
    .replace(/<(?:think|thought|reasoning)>[\s\S]*$/gi, '')
    .replace(/<\|thought\|>[\s\S]*$/gi, '')
    .trim();
}

export async function probeWebGpuSupport(): Promise<WebGpuProbeResult> {
  const crossOriginIsolated = Boolean(globalThis.crossOriginIsolated);
  const navGpu = (navigator as Navigator & { gpu?: { requestAdapter: () => Promise<unknown> } }).gpu;
  const hasOpfs = Boolean(navigator.storage?.getDirectory);

  let freeBytes: number | null = null;
  try {
    const est = await navigator.storage?.estimate?.();
    if (est && typeof est.quota === 'number') {
      freeBytes = Math.max(0, est.quota - (est.usage ?? 0));
    }
  } catch {
    freeBytes = null;
  }

  if (!navGpu) {
    return {
      supported: false,
      crossOriginIsolated,
      hasWebGpu: false,
      shaderF16: false,
      maxBufferSize: 0,
      hasOpfs,
      freeBytes,
      reason: 'WebGPU adapter API unavailable in this browser',
    };
  }

  const adapter = (await navGpu.requestAdapter()) as {
    features?: { has: (f: string) => boolean };
    limits?: { maxBufferSize?: number };
  } | null;
  if (!adapter) {
    return {
      supported: false,
      crossOriginIsolated,
      hasWebGpu: false,
      shaderF16: false,
      maxBufferSize: 0,
      hasOpfs,
      freeBytes,
      reason: 'No WebGPU GPU adapter found',
    };
  }

  const shaderF16 = Boolean(adapter.features?.has?.('shader-f16'));
  const maxBufferSize = Number(adapter.limits?.maxBufferSize ?? 0);

  if (!hasOpfs) {
    return {
      supported: false,
      crossOriginIsolated,
      hasWebGpu: true,
      shaderF16,
      maxBufferSize,
      hasOpfs: false,
      freeBytes,
      reason: 'OPFS unavailable (private browsing or restricted origin)',
    };
  }
  if (freeBytes !== null && freeBytes < MIN_FREE_OPFS_BYTES) {
    return {
      supported: false,
      crossOriginIsolated,
      hasWebGpu: true,
      shaderF16,
      maxBufferSize,
      hasOpfs: true,
      freeBytes,
      reason: 'Less than 6 GiB free origin storage available for local .litertlm weights',
    };
  }
  return {
    supported: true,
    crossOriginIsolated,
    hasWebGpu: true,
    shaderF16,
    maxBufferSize,
    hasOpfs: true,
    freeBytes,
  };
}

export async function hasOpfsCachedModel(): Promise<{ cached: boolean; sizeBytes: number }> {
  if (!navigator.storage?.getDirectory) return { cached: false, sizeBytes: 0 };
  try {
    const root = await navigator.storage.getDirectory();
    const fh = await root.getFileHandle(OPFS_MODEL_FILE);
    const f = await fh.getFile();
    return { cached: true, sizeBytes: f.size };
  } catch {
    return { cached: false, sizeBytes: 0 };
  }
}

export async function importLocalModelToOpfs(
  file: File,
  onProgress?: (loaded: number, total: number) => void,
): Promise<void> {
  if (!navigator.storage?.getDirectory) {
    throw new Error('OPFS is not available in this browser context');
  }
  const probe = await probeWebGpuSupport();
  if (probe.freeBytes !== null && probe.freeBytes < MIN_FREE_OPFS_BYTES) {
    throw new Error(probe.reason || 'Insufficient browser storage (< 6 GiB free)');
  }

  const root = await navigator.storage.getDirectory();
  const handle = await root.getFileHandle(OPFS_MODEL_FILE, { create: true });
  const writable = await handle.createWritable();
  let loaded = 0;
  try {
    for (let offset = 0; offset < file.size; offset += STREAM_CHUNK_BYTES) {
      const slice = file.slice(offset, Math.min(offset + STREAM_CHUNK_BYTES, file.size));
      await writable.write(slice);
      loaded += slice.size;
      onProgress?.(loaded, file.size);
    }
    await writable.close();
  } catch (err) {
    try {
      await writable.abort();
    } catch {
      // ignore
    }
    throw err;
  }
}

export async function clearOpfsModelCache(): Promise<void> {
  await disableWebGpuEngine();
  if (!navigator.storage?.getDirectory) return;
  try {
    const root = await navigator.storage.getDirectory();
    await root.removeEntry(OPFS_MODEL_FILE);
  } catch {
    // ignore missing file
  }
}

function ensureWorker(): Worker {
  worker ??= new Worker(new URL('./webgpuWorker.ts', import.meta.url), { type: 'module' });
  return worker;
}

function callWorkerInit(payload: Extract<WorkerRequest, { type: 'init' }>): Promise<void> {
  const w = ensureWorker();
  return new Promise((resolve, reject) => {
    const onMsg = (ev: MessageEvent<WorkerResponse>) => {
      if (ev.data.type === 'ready') {
        w.removeEventListener('message', onMsg);
        resolve();
      } else if (ev.data.type === 'error' && !ev.data.requestId) {
        w.removeEventListener('message', onMsg);
        reject(new Error(ev.data.message));
      }
    };
    w.addEventListener('message', onMsg);
    w.postMessage(payload);
  });
}

export async function enableWebGpuFromOpfs(): Promise<void> {
  engineReady = false;
  await callWorkerInit({ type: 'init', source: 'opfs', opfsFileName: OPFS_MODEL_FILE });
  engineReady = true;
}

export async function enableWebGpuFromHf(hfUri: string, hfToken?: string | null): Promise<void> {
  engineReady = false;
  if (hfToken !== undefined) setVolatileHfToken(hfToken);
  await callWorkerInit({
    type: 'init',
    source: 'hf',
    hfUri,
    hfToken: volatileHfToken,
  });
  engineReady = true;
}

export async function disableWebGpuEngine(): Promise<void> {
  engineReady = false;
  volatileHfToken = null;
  if (!worker) return;
  try {
    worker.postMessage({ type: 'dispose' } satisfies WorkerRequest);
  } catch {
    // ignore
  }
}

function generateInWorker(opts: {
  systemPrompt: string;
  userPrompt: string;
  temperature: number;
  signal?: AbortSignal;
}): Promise<string> {
  const w = ensureWorker();
  const requestId = `wg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  return new Promise((resolve, reject) => {
    const cleanup = () => {
      w.removeEventListener('message', onMsg);
      opts.signal?.removeEventListener('abort', onAbort);
    };
    const onAbort = () => {
      w.postMessage({ type: 'abort', requestId } satisfies WorkerRequest);
      cleanup();
      reject(new Error('Aborted'));
    };
    const onMsg = (ev: MessageEvent<WorkerResponse>) => {
      const m = ev.data;
      if (m.type === 'done' && m.requestId === requestId) {
        cleanup();
        resolve(m.fullText);
      } else if (m.type === 'error' && m.requestId === requestId) {
        cleanup();
        reject(new Error(m.message));
      }
    };
    opts.signal?.addEventListener('abort', onAbort, { once: true });
    w.addEventListener('message', onMsg);
    w.postMessage({
      type: 'generate',
      requestId,
      systemPrompt: opts.systemPrompt,
      userPrompt: opts.userPrompt,
      temperature: opts.temperature,
      maxOutputTokens: 768,
    } satisfies WorkerRequest);
  });
}

export async function runWebGpuDemoTurn(
  body: AssistantChatRequest,
  onStage?: (ev: { stage: string; status: string; summary: string }) => void,
  signal?: AbortSignal,
): Promise<AssistantChatResponse> {
  const tier0 = await answerDemoQuestionLocally(body, onStage);
  if (tier0.mode === 'refusal' || !engineReady) return tier0;

  const lang = body.language === 'es' ? 'es' : 'en';
  const baseTexts = [tier0.answer];
  const allowedNums = new Set<number>(policy.extractNumbers(baseTexts.join('\n')));

  const systemPrompt =
    lang === 'es'
      ? 'Eres un asistente educativo de datos personales. Nunca diagnostiques ni prescribas. Usa SOLO los números exactos del contexto proporcionado y cita [t1].'
      : 'You are a non-medical educational data assistant. Never diagnose, predict risk, or prescribe. Use ONLY numbers explicitly present in the context and cite [t1].';
  const userPrompt = `Question: ${body.question}\nVerified context [t1]: ${tier0.answer}`;

  try {
    onStage?.({
      stage: 'reflective_companion',
      status: 'running',
      summary: 'Generating in-browser WebGPU synthesis (MedGemma 2 E4B)',
    });
    const raw = await generateInWorker({
      systemPrompt,
      userPrompt,
      temperature: body.research_preview ? 0.3 : 0.15,
      signal,
    });
    const cleaned = stripReasoningTags(raw);
    if (!cleaned) return tier0;

    const gateFn = body.research_preview
      ? policy.verifyExperimentalCompliance
      : policy.verifyTextCompliance;
    const check = gateFn({
      texts: [cleaned],
      allowedNumbers: allowedNums,
      citedIds: ['t1'],
      knownEvidenceIds: new Set(['t1']),
    });
    onStage?.({
      stage: 'reflection',
      status: 'done',
      summary: check.ok
        ? 'Verified browser WebGPU response with Gate 2 firewall'
        : 'WebGPU draft rejected by Gate 2; fell back to DuckDB-WASM Tier 0',
    });
    if (!check.ok) return tier0;

    return {
      ...tier0,
      answer: cleaned,
      model_id: 'medgemma-2-e4b-webgpu',
      mode: 'llm',
    };
  } catch {
    // Graceful automatic fallback to Tier 0 on OOM, worker error, or cancel
    return tier0;
  }
}
