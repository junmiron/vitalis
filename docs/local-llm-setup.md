# Local LLM Setup (Optional Loopback Integration)

Vitalis v2 runs completely offline with **zero GPU or LLM required**—all charts, statistical trends, comparisons, PDF/HTML exports, and deterministic Q&A summaries work without an inference server running.

If you want ChatGPT-style conversational exploration backed by read-only database tools (`get_metric_series`, `compare_metric_periods`, etc.), you can optionally connect any OpenAI-compatible **local** inference runtime listening on loopback (`127.0.0.1`, `localhost`, or `::1`).

## Quick Setup (LM Studio, Ollama, or llama.cpp)

1. Start your local runtime server on loopback:
   - **LM Studio**: Load an instruction-tuned tool-calling model and enable the local server on `http://127.0.0.1:1234/v1`.
   - **Ollama**: Set `VITALIS_LMS_BASE_URL=http://127.0.0.1:11434/v1` in your `.env`.
   - **llama.cpp (`llama-server`)**: Bind `--host 127.0.0.1 --port 1234` with OpenAI-compatible tool support.
2. Copy `.env.example` to `.env` and keep `VITALIS_LMS_BASE_URL` pointed at loopback (non-loopback hosts are rejected by `Settings` and `ensure_loopback_url`).
3. Configure model aliases and fallback rules in `configs/models.yaml` (`auto_fallback_to_first_loaded: true` automatically selects the currently loaded local model).

## Privacy & Runtime Guarantees

- **PII Scrubbing (`vitalis.llm.scrubber`)**: Before sending any prompt or tool snippet to the local inference endpoint, names, email addresses, phone numbers, and free-text identifiers are scrubbed.
- **No Unapproved Data Exfiltration**: Non-loopback URLs fail validation at startup and at request time.
- **SSE Streaming & Resilience**: `/v1/assistant/chat/stream` emits standard `\n\n`-delimited Server-Sent Events and falls back to deterministic answers if the local model server is offline or produces non-compliant phrasing caught by Gate 2.
