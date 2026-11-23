"""Says whether an AI provider is ready, for setup.cmd: `python -m aidwatch.setup_check`.

Follows LLM_PROVIDERS in `.env`, like the app. Gemini is ready with a real key (not the `.env.example`
placeholder); Ollama is ready when it answers at OLLAMA_BASE_URL. It only informs: the app runs without
any AI, so the exit code is always 0.
"""
import json
import os
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

from dotenv import load_dotenv

from aidwatch.llm import DEFAULT_PROVIDER_ORDER, PROVIDERS
from aidwatch.llm.ollama import DEFAULT_OLLAMA_MODELS

GEMINI_PLACEHOLDER = "your_gemini_api_key_here"
OLLAMA_DEFAULT_URL = "http://localhost:11434"


def ollama_models(base_url: str) -> Optional[List[str]]:
    """The models Ollama has pulled, or None if it does not answer."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=3) as resp:
            return [m.get("name", "") for m in json.load(resp).get("models", [])]
    except Exception:
        return None


def provider_status(env: Dict[str, str],
                    list_models: Callable[[str], Optional[List[str]]] = ollama_models) -> List[Tuple[str, bool, str]]:
    """(provider, ready, explanation) for each provider in LLM_PROVIDERS, in order."""
    status = []
    for name in (n.strip().lower() for n in env.get("LLM_PROVIDERS", DEFAULT_PROVIDER_ORDER).split(",")):
        if not name:
            continue
        if name not in PROVIDERS:
            status.append((name, False, "unknown provider name, ignored by the app"))
        elif name == "gemini":
            key = env.get("GEMINI_API_KEY", "").strip()
            if key and key != GEMINI_PLACEHOLDER:
                status.append((name, True, "API key set"))
            else:
                status.append((name, False, "no API key: set GEMINI_API_KEY in .env"))
        elif name == "ollama":
            url = env.get("OLLAMA_BASE_URL") or OLLAMA_DEFAULT_URL
            wanted = [m.strip() for m in env.get("OLLAMA_MODELS", DEFAULT_OLLAMA_MODELS).split(",") if m.strip()]
            pulled = list_models(url)
            if pulled is None:
                status.append((name, False, f"not answering at {url}"))
                continue
            have = [m for m in wanted if m in pulled or f"{m}:latest" in pulled]
            if have:
                status.append((name, True, f"running, model {have[0]}"))
            else:
                status.append((name, False, f"running, but none of {', '.join(wanted)} is pulled: "
                                            f"ollama pull {wanted[0] if wanted else '<model>'}"))
    return status


def main() -> None:
    load_dotenv()
    status = provider_status(dict(os.environ))
    for name, ready, note in status:
        print(f"  {'[ok]' if ready else '[--]'} {name}: {note}")
    if any(ready for _, ready, _ in status):
        print("  AI is ready.")
    else:
        print("  WARNING: no AI provider is ready. The app runs and pages load, but Run now,")
        print("  overviews, briefs and proposals will fail until one of the above is fixed.")


if __name__ == "__main__":
    main()
