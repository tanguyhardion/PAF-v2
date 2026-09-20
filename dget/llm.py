import os
import json
import logging
import re
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field

logger = logging.getLogger("dget.llm")

# Ordered model fallback list requested by the user
MODEL_FALLBACK_LIST: List[str] = [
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

class ItemAnalysisOutput(BaseModel):
    title: str = Field(description="Clear, concise headline of the item")
    summary: str = Field(description="2-3 sentence executive synthesis of what happened and why it matters")
    theme: str = Field(description="Selected exact theme from the allowed list")
    industry: str = Field(description="Selected exact industry from the allowed list")
    relevance_score: int = Field(ge=0, le=100, description="Relevance score from 0 to 100 based on the interest profile")
    relevance_rationale: str = Field(description="Brief 1-sentence explanation of the score")

class GeminiClient:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self._current_model_index = 0

    def _call_gemini_api(self, model_name: str, prompt: str) -> str:
        """
        Direct REST call to Google Gemini generateContent API.
        Compatible across model names with no external heavy SDK requirements.
        """
        import httpx

        if not self.api_key:
            raise ValueError("GEMINI_API_KEY environment variable or parameter is not set.")

        # API endpoint for Gemini v1beta
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.api_key}"
        
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt}
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json"
            }
        }

        with httpx.Client(timeout=30.0) as client:
            response = client.post(url, json=payload)
            if response.status_code == 200:
                data = response.json()
                try:
                    return data["candidates"][0]["content"]["parts"][0]["text"]
                except (KeyError, IndexError) as e:
                    raise RuntimeError(f"Unexpected response structure from model {model_name}: {data}")
            elif response.status_code in [429, 404, 503, 500, 400]:
                raise RuntimeError(f"Model API error ({response.status_code}): {response.text}")
            else:
                response.raise_for_status()
                return ""

    def analyze_with_fallback(self, prompt: str) -> Optional[Dict[str, Any]]:
        """
        Iterates over the fallback list until a model succeeds.
        If a model fails (quota, 429, unavailable, rate-limited), advances to the next model.
        """
        start_index = self._current_model_index
        total_models = len(MODEL_FALLBACK_LIST)

        for attempt in range(total_models):
            idx = (start_index + attempt) % total_models
            model_name = MODEL_FALLBACK_LIST[idx]
            try:
                raw_text = self._call_gemini_api(model_name, prompt)
                parsed = self._extract_and_validate_json(raw_text)
                if parsed:
                    # Successful model
                    self._current_model_index = idx
                    return parsed
            except Exception as e:
                logger.warning(f"Model {model_name} failed: {e}. Trying next model in fallback list...")
                continue

        logger.error("All models in the fallback list failed or were rate-limited.")
        return None

    def _extract_and_validate_json(self, raw_text: str) -> Optional[Dict[str, Any]]:
        if not raw_text:
            return None
        # Clean markdown fences if any
        cleaned = raw_text.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        elif cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

        try:
            data = json.loads(cleaned)
            # Ensure fields exist
            return {
                "title": str(data.get("title", "")).strip(),
                "summary": str(data.get("summary", "")).strip(),
                "theme": str(data.get("theme", "Other")).strip(),
                "industry": str(data.get("industry", "Technology")).strip(),
                "relevance_score": max(0, min(100, int(data.get("relevance_score", 50)))),
                "relevance_rationale": str(data.get("relevance_rationale", "")).strip(),
            }
        except Exception as e:
            logger.warning(f"JSON validation failed on text: {raw_text[:200]}... Error: {e}")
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
        themes_str = "\n".join([f"- {t}" for t in allowed_themes])
        industries_str = "\n".join([f"- {i}" for i in allowed_industries])

        # Truncate content_text if overly long
        truncated_content = content_text[:3500] if content_text else raw_title

        prompt = f"""You are an intelligence analyst structuring incoming market and tech news.

USER INTEREST PROFILE:
{interest_profile}

ALLOWED THEMES (choose the single closest one from this exact list):
{themes_str}

ALLOWED INDUSTRIES (choose the single closest one from this exact list):
{industries_str}

ARTICLE / ITEM:
Source: {source_name}
Title: {raw_title}
Content:
{truncated_content}

TASK:
1. Provide a refined, objective title.
2. Produce a high-density 2-3 sentence executive summary (what happened, key actors, tactical or strategic impact).
3. Select exact `theme` from ALLOWED THEMES.
4. Select exact `industry` from ALLOWED INDUSTRIES.
5. Score relevance from 0 to 100 strictly according to the USER INTEREST PROFILE:
   - 80-100: Direct hit on key focus areas, high strategic value.
   - 50-79: Related or moderate impact.
   - 0-49: Generic, noise, PR fluff, or irrelevant.
6. Provide a 1-sentence `relevance_rationale`.

OUTPUT STRICTLY IN JSON FORMAT conforming to:
{{
  "title": "string",
  "summary": "string",
  "theme": "string",
  "industry": "string",
  "relevance_score": integer (0-100),
  "relevance_rationale": "string"
}}
"""
        # First attempt
        result = self.analyze_with_fallback(prompt)
        if result:
            return result

        # One retry attempt with simplified reminder
        retry_prompt = prompt + "\n\nCRITICAL: Respond ONLY with valid JSON. Do not include introductory or trailing markdown notes."
        logger.info(f"Retrying analysis for '{raw_title}'...")
        return self.analyze_with_fallback(retry_prompt)

