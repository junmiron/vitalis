/// <reference lib="webworker" />

export type WorkerRequest =
  | {
      type: 'init';
      source: 'opfs' | 'hf';
      opfsFileName?: string;
      hfUri?: string;
      hfToken?: string | null;
      maxNumTokens?: number;
    }
  | {
      type: 'generate';
      requestId: string;
      systemPrompt: string;
      userPrompt: string;
      temperature?: number;
      maxOutputTokens?: number;
    }
  | { type: 'abort'; requestId: string }
  | { type: 'dispose' };

export type WorkerResponse =
  | { type: 'ready' }
  | { type: 'chunk'; requestId: string; text: string }
  | { type: 'done'; requestId: string; fullText: string }
  | { type: 'error'; requestId?: string; message: string };

import type { Conversation, Engine } from '@litert-lm/core';

type LiteRtModule = typeof import('@litert-lm/core');

let litert: LiteRtModule | null = null;
let engine: Engine | null = null;
let activeConversation: Conversation | null = null;
let activeRequestId: string | null = null;

function extractChunkText(msg: { content?: string | Array<{ type: string; text?: string }> }): string {
  if (!msg.content) return '';
  if (typeof msg.content === 'string') return msg.content;
  return msg.content
    .filter((part): part is { type: 'text'; text: string } => part.type === 'text' && typeof part.text === 'string')
    .map((part) => part.text)
    .join('');
}

async function cleanupConversation() {
  if (activeConversation) {
    try {
      await activeConversation.delete();
    } catch {
      // ignore cleanup failures
    }
    activeConversation = null;
  }
}

async function cleanupEngine() {
  await cleanupConversation();
  if (engine) {
    try {
      await engine.delete();
    } catch {
      // ignore cleanup failures
    }
    engine = null;
  }
}

self.onmessage = async (event: MessageEvent<WorkerRequest>) => {
  const msg = event.data;
  try {
    if (msg.type === 'dispose') {
      await cleanupEngine();
      self.postMessage({ type: 'ready' } satisfies WorkerResponse);
      return;
    }

    if (msg.type === 'abort') {
      if (activeRequestId === msg.requestId && activeConversation) {
        try {
          activeConversation.cancel();
        } catch {
          // ignore
        }
      }
      return;
    }

    if (msg.type === 'init') {
      await cleanupEngine();
      litert ??= await import('@litert-lm/core');
      let modelInput: File | { url: string; accessToken?: string };
      if (msg.source === 'opfs') {
        const root = await navigator.storage.getDirectory();
        const fileHandle = await root.getFileHandle(msg.opfsFileName || 'medgemma-2-e4b.litertlm');
        modelInput = await fileHandle.getFile();
      } else {
        const hfUri = (msg.hfUri || '').trim();
        if (!hfUri) throw new Error('Hugging Face URI is empty');
        modelInput = msg.hfToken?.trim()
          ? { url: hfUri, accessToken: msg.hfToken.trim() }
          : { url: hfUri };
      }

      engine = await litert.Engine.create({
        model: modelInput,
        backend: litert.Backend.GPU,
        mainExecutorSettings: {
          maxNumTokens: msg.maxNumTokens ?? 4096,
        },
      });
      self.postMessage({ type: 'ready' } satisfies WorkerResponse);
      return;
    }

    if (msg.type === 'generate') {
      if (!engine) {
        self.postMessage({
          type: 'error',
          requestId: msg.requestId,
          message: 'WebGPU engine is not initialized',
        } satisfies WorkerResponse);
        return;
      }
      await cleanupConversation();
      activeRequestId = msg.requestId;
      const conv = await engine.createConversation({
        sessionConfig: {
          samplerParams: {
            temperature: msg.temperature ?? 0.15,
            k: 40,
            p: 0.9,
          },
          maxOutputTokens: msg.maxOutputTokens ?? 1024,
        },
        preface: {
          messages: [{ role: 'system', content: msg.systemPrompt }],
        },
        filterChannelContentFromKvCache: true,
      });
      activeConversation = conv;

      const stream = conv.sendMessageStreaming({
        role: 'user',
        content: msg.userPrompt,
      });
      const reader = stream.getReader();
      let fullText = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        const delta = extractChunkText(value);
        if (delta) {
          fullText += delta;
          self.postMessage({ type: 'chunk', requestId: msg.requestId, text: delta } satisfies WorkerResponse);
        }
        if (value.finish_reason) break;
      }
      await cleanupConversation();
      activeRequestId = null;
      self.postMessage({ type: 'done', requestId: msg.requestId, fullText } satisfies WorkerResponse);
    }
  } catch (err) {
    await cleanupConversation();
    activeRequestId = null;
    self.postMessage({
      type: 'error',
      requestId: msg.type === 'generate' ? msg.requestId : undefined,
      message: err instanceof Error ? err.message : String(err),
    } satisfies WorkerResponse);
  }
};
