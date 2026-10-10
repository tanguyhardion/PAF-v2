import os
from typing import List, Optional
from langchain_google_genai import ChatGoogleGenerativeAI

from aidwatch.llm.base import LLMProvider

# Ordered model fallback list requested by the user
GEMINI_MODELS: List[str] = [
    'gemini-3.8-flash',
    'gemini-3.7-flash',
    'gemini-3.6-flash',
    'gemini-3.1-pro',
    'gemini-3.5-flash',
    'gemini-3-flash',
    'gemini-2.5-pro',
    'gemini-3.1-flash-lite',
    'gemini-3.5-flash-lite',
    'gemini-2.5-flash',
    'gemini-2-flash',
    'gemini-2.5-flash-lite',
    'gemini-2-flash-lite',
    'gemma-4-31b',
    'gemma-4-26b',
]


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: Optional[str] = None, models: Optional[List[str]] = None):
        super().__init__(models or GEMINI_MODELS)
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _build_chat_model(self, model_name: str) -> ChatGoogleGenerativeAI:
        # Retries are disabled so a rate-limited model hands over to the next one immediately.
        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=self.api_key,
            temperature=0.1,
            max_retries=0,
            timeout=30,
        )
