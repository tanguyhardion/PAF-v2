import os
import logging
from typing import Dict, Any, Optional, List
from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI

logger = logging.getLogger("aidwatch.llm")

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

ANALYSIS_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are an intelligence analyst structuring incoming market and tech news."),
    ("human", """USER INTEREST PROFILE:
{interest_profile}

ALLOWED THEMES (choose the single closest one from this exact list):
{themes}

ALLOWED INDUSTRIES (choose the single closest one from this exact list):
{industries}

ARTICLE / ITEM:
Source: {source_name}
Title: {raw_title}
Content:
{content}

TASK:
1. Provide a refined, objective title.
2. Produce a high-density 2-3 sentence executive summary (what happened, key actors, tactical or strategic impact).
3. Select exact `theme` from ALLOWED THEMES.
4. Select exact `industry` from ALLOWED INDUSTRIES.
5. Score relevance from 0 to 100 strictly according to the USER INTEREST PROFILE:
   - 80-100: Direct hit on key focus areas, high strategic value.
   - 50-79: Related or moderate impact.
   - 0-49: Generic, noise, PR fluff, or irrelevant.
6. Provide a 1-sentence `relevance_rationale`.{reminder}"""),
])


class GeminiClient:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self._current_model_index = 0
        self._chains: Dict[str, Runnable] = {}

    def _chain_for(self, model_name: str) -> Runnable:
        """
        Prompt -> Gemini chat model -> schema-validated ItemAnalysisOutput.
        Retries are disabled so a rate-limited model hands over to the next one immediately.
        """
        if model_name not in self._chains:
            llm = ChatGoogleGenerativeAI(
                model=model_name,
                google_api_key=self.api_key,
                temperature=0.1,
                max_retries=0,
                timeout=30,
            )
            self._chains[model_name] = ANALYSIS_PROMPT | llm.with_structured_output(ItemAnalysisOutput)
        return self._chains[model_name]

    def analyze_with_fallback(self, inputs: Dict[str, str]) -> Optional[Dict[str, Any]]:
        """
        Iterates over the fallback list until a model succeeds, starting from the last model that worked.
        If a model fails (quota, 429, unavailable, invalid output), advances to the next model.
        """
        start_index = self._current_model_index
        total_models = len(MODEL_FALLBACK_LIST)

        for attempt in range(total_models):
            idx = (start_index + attempt) % total_models
            model_name = MODEL_FALLBACK_LIST[idx]
            try:
                result = self._chain_for(model_name).invoke(inputs)
                if result:
                    self._current_model_index = idx
                    return self._normalize(result)
            except Exception as e:
                logger.warning(f"Model {model_name} failed: {e}. Trying next model in fallback list...")
                continue

        logger.error("All models in the fallback list failed or were rate-limited.")
        return None

    @staticmethod
    def _normalize(result: ItemAnalysisOutput) -> Dict[str, Any]:
        return {
            "title": result.title.strip(),
            "summary": result.summary.strip(),
            "theme": result.theme.strip() or "Other",
            "industry": result.industry.strip() or "Technology",
            "relevance_score": result.relevance_score,
            "relevance_rationale": result.relevance_rationale.strip(),
        }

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
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY environment variable or parameter is not set.")

        inputs = {
            "interest_profile": interest_profile,
            "themes": "\n".join([f"- {t}" for t in allowed_themes]),
            "industries": "\n".join([f"- {i}" for i in allowed_industries]),
            "source_name": source_name,
            "raw_title": raw_title,
            # Truncate content_text if overly long
            "content": content_text[:3500] if content_text else raw_title,
            "reminder": "",
        }

        # First attempt
        result = self.analyze_with_fallback(inputs)
        if result:
            return result

        # One retry attempt with a stricter reminder
        logger.info(f"Retrying analysis for '{raw_title}'...")
        inputs["reminder"] = "\n\nCRITICAL: Follow the output schema exactly. Every field is required."
        return self.analyze_with_fallback(inputs)
