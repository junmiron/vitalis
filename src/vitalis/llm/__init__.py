"""Optional loopback-only LLM gateway, dual-gate compliance firewall, and tool assistant."""

from .assistant import AssistantResult, ToolTrace, run_assistant_chat
from .client import (
    LOOPBACK_HOSTS,
    CompletionResult,
    GatewayError,
    LLMGateway,
    StructuredResult,
    ensure_loopback_url,
)
from .fallback import build_deterministic_chat_answer, build_deterministic_summary
from .policy import (
    ComplianceResult,
    RefusalCategory,
    classify_prohibited_intent,
    extract_numbers,
    refusal_message,
    verify_text_compliance,
)
from .prompts import (
    PROMPT_VERSION,
    NarrativeOutcome,
    build_assistant_messages,
    build_summary_messages,
    render_narrative_prompt,
)
from .routing import ModelRouter, RoleConfig, load_model_router
from .scrubber import ScrubResult, contains_pii, scrub
from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    ChatDecision,
    DataQueryAnswer,
    ExploratorySection,
    ExploratorySummary,
    LLMChatDraft,
    LLMNarrativeDraft,
    ToolCallSpec,
    validate_chat_answer,
    validate_narrative,
)

__all__ = [
    "AssistantResult",
    "ChatDecision",
    "CompletionResult",
    "ComplianceResult",
    "DataQueryAnswer",
    "ExploratorySection",
    "ExploratorySummary",
    "GatewayError",
    "LLMChatDraft",
    "LLMGateway",
    "LLMNarrativeDraft",
    "LOOPBACK_HOSTS",
    "MEDICAL_DISCLAIMERS",
    "ModelRouter",
    "NarrativeOutcome",
    "PROMPT_VERSION",
    "RELIABILITY_WARNINGS",
    "RefusalCategory",
    "RoleConfig",
    "ScrubResult",
    "StructuredResult",
    "ToolCallSpec",
    "ToolTrace",
    "build_assistant_messages",
    "build_deterministic_chat_answer",
    "build_deterministic_summary",
    "build_summary_messages",
    "classify_prohibited_intent",
    "contains_pii",
    "ensure_loopback_url",
    "extract_numbers",
    "load_model_router",
    "refusal_message",
    "render_narrative_prompt",
    "run_assistant_chat",
    "scrub",
    "validate_chat_answer",
    "validate_narrative",
    "verify_text_compliance",
]
