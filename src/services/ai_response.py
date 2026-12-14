"""Shared Gemini transport for text and JSON generation."""
import json
import logging
from typing import Any

from google import genai
from google.genai import types
from src.config.ConfigHelper import ConfigHelper

logger = logging.getLogger(__name__)


class GeminiClient:
    def __init__(self, config: dict | None = None):
        self.config = config if config is not None else ConfigHelper().config

    @property
    def model(self) -> str:
        model = self.config.get('gemini_api', {}).get('model')
        if not isinstance(model, str) or not model.strip():
            raise ValueError('Gemini model is not configured.')
        return model.strip()

    def _generate(self, system: str, user: str | dict | list, *,
                  max_tokens: int, temperature: float, timeout_ms: int,
                  json_output: bool = False, response_schema: Any = None,
                  model: str | None = None) -> str | None:
        try:
            credentials = self.config.get('gemini_api', {}).get('credentials') or []
            api_key = credentials[0] if credentials else None
            if not isinstance(api_key, str) or not api_key.strip():
                raise ValueError('Gemini API key is not configured.')
            contents = user if isinstance(user, str) else json.dumps(
                user, ensure_ascii=False, allow_nan=False)
            options = dict(system_instruction=system, temperature=temperature,
                           max_output_tokens=max_tokens)
            if json_output:
                options['response_mime_type'] = 'application/json'
                if response_schema is not None:
                    options['response_schema'] = response_schema
            with genai.Client(api_key=api_key.strip(),
                              http_options=types.HttpOptions(timeout=timeout_ms)) as client:
                response = client.models.generate_content(
                    model=model or self.model,
                    contents=contents,
                    config=types.GenerateContentConfig(**options))
                candidates = response.candidates or []
                if not candidates:
                    logger.warning('Gemini returned no candidates.')
                    return None
                reason = candidates[0].finish_reason
                if getattr(reason, 'value', reason) != 'STOP':
                    logger.warning('Gemini response did not finish normally.')
                    return None
                text = (response.text or '').strip()
                return text or None
        except Exception as exc:
            # Avoid logging request bodies, credentials or raw provider errors.
            logger.warning('Gemini generation failed: %s', type(exc).__name__)
            return None

    def generate_text(self, system: str, user: str | dict | list, *,
                      max_tokens: int = 512, temperature: float = 0.3,
                      timeout_ms: int = 15000, model: str | None = None) -> str | None:
        return self._generate(system, user, max_tokens=max_tokens,
                              temperature=temperature, timeout_ms=timeout_ms,
                              model=model)

    def generate_json(self, system: str, user: str | dict | list, *,
                      max_tokens: int = 2500, temperature: float = 0.1,
                      timeout_ms: int = 45000, response_schema: Any = None,
                      model: str | None = None) -> dict | list | None:
        text = self._generate(system, user, max_tokens=max_tokens,
                              temperature=temperature, timeout_ms=timeout_ms,
                              json_output=True, response_schema=response_schema,
                              model=model)
        if text is None:
            return None
        try:
            result = json.loads(text)
            return result if isinstance(result, (dict, list)) else None
        except ValueError:
            logger.warning('Gemini returned invalid JSON.')
            return None


# Compatibility with the existing ai_recommendations.py service.
def get_model() -> str:
    return GeminiClient().model


def ask_json(system: str, payload: dict, max_tokens: int = 2500, *,
             model: str | None = None, response_schema: Any = None) -> dict | list | None:
    try:
        return GeminiClient().generate_json(system, payload, max_tokens=max_tokens,
                                            model=model, response_schema=response_schema)
    except Exception as exc:
        logger.warning('Gemini JSON client unavailable: %s', type(exc).__name__)
        return None
