"""Asistente IA opcional de KlinCAD (aislado del nucleo determinista y de la UI)."""

from klincad.ai.assistant import (
    AiAssistant,
    AiConfig,
    AiError,
    AiMode,
    AiProviderKind,
    AiResponse,
    AiSuggestion,
    Assistant,
    HeuristicAssistant,
    analyze,
    create_assistant,
    heuristic_analyze,
)

__all__ = [
    "AiMode",
    "AiProviderKind",
    "AiConfig",
    "AiResponse",
    "AiSuggestion",
    "AiAssistant",
    "Assistant",
    "HeuristicAssistant",
    "AiError",
    "analyze",
    "create_assistant",
    "heuristic_analyze",
]
