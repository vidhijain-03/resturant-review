"""Generate constrained restaurant review replies; never send clinic text."""
import json
import logging
import os
import re
from google import genai
from google.genai import types
from src.prompt.prompt import ReviewResponsePrompt

logger = logging.getLogger(__name__)

# Basic precaution, not a comprehensive PII or safety classifier.
SENSITIVE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\d[\s().+-]*){7,}|"
    r"\b(?:allerg\w*|hospital\w*|poison\w*|injur\w*|assault\w*|"
    r"harass\w*|discriminat\w*|lawsuit|fraud|medical|patient|"
    r"refund|password|credit card|phone number|address)\b", re.I
)


class AIResponse:
    def __init__(self, config):
        self.config = config
        self.review_prompt = ReviewResponsePrompt()

    def generate(self, business_type, rating, review_text):
        """Return (reply or None, eligible_for_auto_publish)."""
        if str(business_type or '').strip().lower() != 'restaurant':
            return None, False
        review_text = review_text or ''
        if SENSITIVE.search(review_text):
            return None, False
        api_key = self.config['gemini_api']['credentials'][0]
        model = self.config['gemini_api']['model']
        if not api_key or not model:
            logger.warning('Gemini configuration missing; review remains pending.')
            return None, False
        try:
            prompt = self.review_prompt.generate_prompt(
                business_type=business_type,
                rating=rating,
                review_text=review_text
            )
            
            with genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15000)) as client:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt["user"],
                    config=types.GenerateContentConfig(
                        system_instruction=prompt["system"],
                        temperature=0.3,
                        max_output_tokens=512
                    )
                )

                reply = (response.text or '').strip()
            if not reply or  SENSITIVE.search(reply) or re.search(r'https?://|www\.|[<>]', reply, re.I):
                return None, False
            # Opt in to auto-publishing after provider/privacy review and testing.
            auto_publish = rating >= 4 and os.getenv('AUTO_PUBLISH_POSITIVE', 'false').lower() == 'true'
            return reply, auto_publish
        except Exception:
            # Avoid logging provider errors that may contain customer text or secrets.
            logger.warning('AI reply generation failed; review remains pending.')
            return None, False
