import os
from typing import List, Optional
from langchain_ollama import ChatOllama

from aidwatch.llm.base import LLMProvider

DEFAULT_OLLAMA_MODELS = "llama3.1:8b"


class OllamaProvider(LLMProvider):
    """Local models served by Ollama (https://ollama.com). Pull them first, e.g. `ollama pull llama3.1:8b`."""

    name = "ollama"

    def __init__(self, base_url: Optional[str] = None, models: Optional[List[str]] = None):
        env_models = os.getenv("OLLAMA_MODELS", DEFAULT_OLLAMA_MODELS)
        super().__init__(models or [m.strip() for m in env_models.split(",") if m.strip()])
        self.base_url = base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")

    def is_configured(self) -> bool:
        return bool(self.base_url and self.models)

    def _build_chat_model(self, model_name: str) -> ChatOllama:
        # Local inference is slower than a hosted API, so allow a longer request timeout.
        # Ollama's default context window is small; the overview prompt (many signals at once) needs more.
        return ChatOllama(
            model=model_name,
            base_url=self.base_url,
            temperature=0.1,
            num_ctx=int(os.getenv("OLLAMA_NUM_CTX", "8192")),
            client_kwargs={"timeout": 300},
        )
