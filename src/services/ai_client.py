"""Compatibility import for the shared Gemini transport."""
from src.services.ai_response import GeminiClient, ask_json, get_model

__all__ = ["GeminiClient", "ask_json", "get_model"]
