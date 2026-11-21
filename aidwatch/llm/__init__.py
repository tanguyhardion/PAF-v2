import os
import logging
from typing import Dict, Any, Optional, List, Type

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel

from aidwatch.llm.base import CONTENT_TYPES, LLMProvider, ItemAnalysisOutput, ANALYSIS_PROMPT, language_note
from aidwatch.llm.gemini import GeminiProvider
from aidwatch.llm.ollama import OllamaProvider

logger = logging.getLogger("aidwatch.llm")

PROVIDERS: Dict[str, Type[LLMProvider]] = {
    "gemini": GeminiProvider,
    "ollama": OllamaProvider,
}

DEFAULT_PROVIDER_ORDER = "gemini,ollama"
RETRY_NOTE = "\n\nCRITICAL: Follow the output schema exactly. Every field is required."


class LLMClient:
    """
    Tries each provider in order (Gemini first by default, then local Ollama) and returns the first
    successful analysis. Providers that are not configured (e.g. no Gemini API key) are skipped.
    """

    def __init__(self, providers: Optional[List[LLMProvider]] = None, output_language: str = "English"):
        # Every text the models write is in this language (see language_note)
        self.output_language = output_language
        if providers is None:
            order = os.getenv("LLM_PROVIDERS", DEFAULT_PROVIDER_ORDER)
            providers = []
            for name in (n.strip().lower() for n in order.split(",")):
                if not name:
                    continue
                if name not in PROVIDERS:
                    logger.warning(f"Unknown LLM provider '{name}' in LLM_PROVIDERS, ignoring.")
                    continue
                providers.append(PROVIDERS[name]())
        self.providers = providers

    def _analyze(self, inputs: Dict[str, str], **task) -> Optional[Dict[str, Any]]:
        for provider in self.providers:
            if not provider.is_configured():
                continue
            result = provider.analyze(inputs, **task)
            if result:
                return result
            logger.warning(f"Provider '{provider.name}' failed, falling back to the next provider...")
        return None

    def analyze_item(
        self,
        raw_title: str,
        content_text: str,
        source_name: str,
        interest_profile: str,
        allowed_themes: List[str],
        allowed_industries: List[str]
    ) -> Optional[Dict[str, Any]]:
        """
        Analyzes an article or snippet. Performs 1 retry if malformed.
        """
        if not any(p.is_configured() for p in self.providers):
            raise ValueError("No LLM provider is configured. Set GEMINI_API_KEY and/or OLLAMA_BASE_URL.")

        inputs = {
            "interest_profile": interest_profile,
            "themes": "\n".join([f"- {t}" for t in allowed_themes]),
            "industries": "\n".join([f"- {i}" for i in allowed_industries]),
            "content_types": "\n".join([f"- {c}" for c in CONTENT_TYPES]),
            "source_name": source_name,
            "raw_title": raw_title,
            # Truncate content_text if overly long
            "content": content_text[:3500] if content_text else raw_title,
            "reminder": language_note(self.output_language),
        }

        # First attempt
        result = self._analyze(inputs)
        if result:
            return result

        # One retry attempt with a stricter reminder
        logger.info(f"Retrying analysis for '{raw_title}'...")
        inputs["reminder"] = language_note(self.output_language) + RETRY_NOTE
        return self._analyze(inputs)

    def structured(
        self,
        prompt: ChatPromptTemplate,
        schema: Type[BaseModel],
        inputs: Dict[str, str],
    ) -> Optional[Dict[str, Any]]:
        """
        Runs any prompt against a Pydantic schema through the same provider/model fallback.
        `inputs` must include a "reminder" key (used for the stricter retry). Performs 1 retry.
        """
        if not any(p.is_configured() for p in self.providers):
            raise ValueError("No LLM provider is configured. Set GEMINI_API_KEY and/or OLLAMA_BASE_URL.")
        inputs = {**inputs, "reminder": language_note(self.output_language)}
        result = self._analyze(inputs, prompt=prompt, schema=schema)
        if result:
            return result
        inputs["reminder"] = language_note(self.output_language) + RETRY_NOTE
        return self._analyze(inputs, prompt=prompt, schema=schema)


__all__ = [
    "LLMClient",
    "LLMProvider",
    "GeminiProvider",
    "OllamaProvider",
    "PROVIDERS",
    "ItemAnalysisOutput",
    "ANALYSIS_PROMPT",
]
