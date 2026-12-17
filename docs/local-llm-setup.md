# Local LLM Setup (Optional Loopback Integration)

Vitalis v2 runs completely offline with **zero GPU or LLM required**—all charts, statistical trends, comparisons, PDF/HTML exports, and deterministic Q&A summaries work without an inference server running.

If you want ChatGPT-style conversational exploration backed by read-only database tools (`get_metric_series`, `compare_metric_periods`, etc.), you can optionally connect any OpenAI-compatible **local** inference runtime listening on loopback (`127.0.0.1`, `localhost`, or `::1`).

## Quick Setup (LM Studio, Ollama, or llama.cpp)

1. Start your local runtime server on loopback:
   - **LiteRT-LM (default)**: Run `litert-lm serve` with `medgemma-2-e4b-it` (or your `.litertlm` bundle) on `http://127.0.0.1:9379/v1` (supports text chat, structured JSON, and optional vision lab extraction).
   - **LM Studio**: Load an instruction-tuned tool-calling model, set `VITALIS_LMS_BASE_URL=http://127.0.0.1:1234/v1`, and enable the local server.
   - **Ollama**: Set `VITALIS_LMS_BASE_URL=http://127.0.0.1:11434/v1` in your `.env`.
   - **llama.cpp or another OpenAI-compatible runtime**: Bind it to loopback on any port, for example `http://127.0.0.1:8080/v1`.
2. Copy `.env.example` to `.env` and keep `VITALIS_LMS_BASE_URL` pointed at loopback (non-loopback hosts are rejected by `Settings` and `ensure_loopback_url`).
3. Configure model aliases and fallback rules in `configs/models.yaml` (`auto_fallback_to_first_loaded: true` selects the first model returned by `GET /v1/models`). Use the exact id reported by that endpoint; a display name or filename may be rejected as `model_not_found`. For example, the tested local runtime reported `Inkling 2 Mini`, not `Inkling-2-Mini-NVFP4-MX8`.
4. Open the **Data Assistant** page and use **Configure Local LLM** to set the model and `max_tokens`. Reasoning models spend tokens on internal reasoning and can return an empty `content` at low limits; 1800–4096 tokens is a practical range.

Experimental AI Research Preview requires explicit consent and a reachable LLM. It runs an isolated multi-call loop and returns hypotheses with a speculative notice; it is never a deterministic masquerade. Standard Mode remains available with no server running.

## Privacy & Runtime Guarantees

- **PII Scrubbing (`vitalis.llm.scrubber`)**: Before sending any prompt or tool snippet to the local inference endpoint, names, email addresses, phone numbers, and free-text identifiers are scrubbed.
- **No Unapproved Data Exfiltration**: Non-loopback URLs fail validation at startup and at request time.
- **SSE Streaming & Resilience**: `/v1/assistant/chat/stream` emits standard `\n\n`-delimited Server-Sent Events and falls back to deterministic answers if the local model server is offline or produces non-compliant phrasing caught by Gate 2.
