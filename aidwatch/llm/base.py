import json
import logging
from abc import ABC, abstractmethod
from typing import Callable, Dict, Any, Optional, List, Tuple, Type
from pydantic import BaseModel, Field
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from aidwatch.geography import fit_geography

logger = logging.getLogger("aidwatch.llm")


# What kind of item it is, so the team can find e.g. every regulatory text or every deal
CONTENT_TYPES = [
    "News",
    "Regulation & Guidance",
    "Report & Research",
    "Product Launch",
    "Deal & Funding",
    "Case Study",
    "Opinion & Analysis",
    "Event",
    "Other",
]
MAX_ENTITIES = 8
MAX_ENTITY_CHARS = 60


class ItemAnalysisOutput(BaseModel):
    title: str = Field(description="Clear, concise headline of the item")
    summary: str = Field(description="2-3 sentence executive synthesis of what happened and why it matters")
    theme: str = Field(description="Selected exact theme from the allowed list")
    industry: str = Field(description="Selected exact industry from the allowed list")
    relevance_score: int = Field(ge=0, le=100, description="Relevance score from 0 to 100 based on the interest profile")
    relevance_rationale: str = Field(description="Brief 1-sentence explanation of the score")
    # Optional, so a small model that leaves them out still gives a usable analysis
    client_implication: str = Field(default="", description="1-2 sentences: what this means for the clients in the "
                                                            "interest profile and what they should consider doing")
    eminence_angle: str = Field(default="", description="1 sentence: a point of view the team could publish or "
                                                        "present about this")
    content_type: str = Field(default="", description="Selected exact content type from the allowed list")
    entities: List[str] = Field(default_factory=list, description="Up to 8 organisations, regulators, laws or "
                                                                  "products the item is about, by their usual name")
    geography: str = Field(default="", description="Where it happens: a country's English name, else a region "
                                                   "(Europe, North America, Latin America, Asia-Pacific, Middle "
                                                   "East & Africa), else Global")


ANALYSIS_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are an intelligence analyst structuring incoming market and tech news."),
    ("human", """USER INTEREST PROFILE:
{interest_profile}

ALLOWED THEMES (choose the single closest one from this exact list):
{themes}

ALLOWED INDUSTRIES (choose the single closest one from this exact list):
{industries}

ALLOWED CONTENT TYPES (choose the single closest one from this exact list):
{content_types}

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
6. Provide a 1-sentence `relevance_rationale`.
7. `client_implication`: 1-2 sentences on what this means for the clients described in the USER INTEREST PROFILE
   and what they should consider doing. Stick to what the item supports.
8. `eminence_angle`: 1 sentence giving a point of view the team could publish or present about this.
9. Select exact `content_type` from ALLOWED CONTENT TYPES.
10. `entities`: up to 8 organisations, regulators, laws or products the item is about (e.g. "ECB", "AI Act").
11. `geography`: where the news happens or applies, as precisely as you are sure of. The English name of one
   country (e.g. "Luxembourg", "United States") when it is about one country; else one region (Europe, North
   America, Latin America, Asia-Pacific, Middle East & Africa) when it spans several countries of that region or
   the country is unclear; else "Global". Judge from the content first; when it does not say, use the
   publisher's country if you know it. An EU law or EU body is "Europe".{reminder}"""),
])


class LLMProvider(ABC):
    """
    A connector to one LLM backend. Subclasses only declare which models to try and how to
    build a LangChain chat model; the model cascade and output normalization are shared.
    """

    name: str = "provider"

    def __init__(self, models: List[str]):
        self.models = models
        self._current_model_index = 0
        self._chains: Dict[Tuple[int, type, str], Runnable] = {}

    @abstractmethod
    def is_configured(self) -> bool:
        """Whether this provider has what it needs (key, endpoint, models) to be tried at all."""

    @abstractmethod
    def _build_chat_model(self, model_name: str) -> BaseChatModel:
        """Instantiate the LangChain chat model for one model name."""

    def _chain_for(self, model_name: str, prompt: ChatPromptTemplate, schema: Type[BaseModel]) -> Runnable:
        """Prompt -> chat model -> schema-validated output."""
        key = (id(prompt), schema, model_name)
        if key not in self._chains:
            llm = self._build_chat_model(model_name)
            self._chains[key] = prompt | llm.with_structured_output(schema)
        return self._chains[key]

    def analyze(
        self,
        inputs: Dict[str, str],
        prompt: Optional[ChatPromptTemplate] = None,
        schema: Optional[Type[BaseModel]] = None,
        normalizer: Optional[Callable[[Any], Dict[str, Any]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Iterates over this provider's models until one succeeds, starting from the last model that worked.
        If a model fails (quota, 429, unavailable, invalid output), advances to the next model.
        Defaults to the news item analysis; pass `prompt`, `schema` and `normalizer` for other tasks.
        """
        prompt = prompt or ANALYSIS_PROMPT
        schema = schema or ItemAnalysisOutput
        normalizer = normalizer or (normalize if schema is ItemAnalysisOutput else lambda r: r.model_dump())

        start_index = self._current_model_index
        total_models = len(self.models)

        for attempt in range(total_models):
            idx = (start_index + attempt) % total_models
            model_name = self.models[idx]
            try:
                result = self._chain_for(model_name, prompt, schema).invoke(inputs)
                if result:
                    self._current_model_index = idx
                    return {**normalizer(result), "llm_model": f"{self.name}/{model_name}"}
            except Exception as e:
                logger.warning(f"[{self.name}] Model {model_name} failed: {e}. Trying next model...")

        logger.error(f"[{self.name}] All models failed or were rate-limited.")
        return None


def language_note(language: str) -> str:
    """What every prompt adds (through its {reminder}) so the model writes in the chosen language. English, the
    prompts' own language, needs nothing. Tags must stay as configured, so filters keep working."""
    if not language or language == "English":
        return ""
    return (f"\n\nWrite every free-text field in {language}. Keep the names of organisations, laws and products "
            "as they are, and give any theme, industry, content type or other listed value exactly as listed.")


# Catch-all entries a taxonomy may use for "none of the above", e.g. "Other" or "Cross-Industry"
_CATCH_ALL_WORDS = ("other", "cross", "general", "misc")


def fit_to_taxonomy(value: str, allowed: List[str]) -> str:
    """The allowed entry the model meant, so filters and overviews only see configured tags.

    An exact match (ignoring case and spaces) is kept; anything else goes to the list's catch-all entry,
    or to "Other" when the list has none. With no list configured, the model's answer is kept.
    """
    if not allowed:
        return (value or "").strip() or "Other"
    wanted = " ".join((value or "").split()).casefold()
    for entry in allowed:
        if " ".join(entry.split()).casefold() == wanted:
            return entry
    for entry in allowed:
        if any(word in entry.casefold() for word in _CATCH_ALL_WORDS):
            return entry
    return "Other"


def clean_entities(names: List[str]) -> List[str]:
    """Named entities without blanks, over-long strings or repeats (ignoring case), at most MAX_ENTITIES."""
    kept: List[str] = []
    for name in names or []:
        name = " ".join(str(name).split()).strip(" .,;:")
        if name and len(name) <= MAX_ENTITY_CHARS and name.casefold() not in {k.casefold() for k in kept}:
            kept.append(name)
    return kept[:MAX_ENTITIES]


def parse_entities(value: Optional[str]) -> List[str]:
    """The stored entities column (a JSON list) as a list; [] for older items or bad data."""
    try:
        names = json.loads(value) if value else []
    except ValueError:
        return []
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


def normalize(result: ItemAnalysisOutput) -> Dict[str, Any]:
    return {
        "title": result.title.strip(),
        "summary": result.summary.strip(),
        "theme": result.theme.strip() or "Other",
        "industry": result.industry.strip() or "Technology",
        "relevance_score": result.relevance_score,
        "relevance_rationale": result.relevance_rationale.strip(),
        "client_implication": " ".join(result.client_implication.split()),
        "eminence_angle": " ".join(result.eminence_angle.split()),
        "content_type": result.content_type.strip(),
        "entities": clean_entities(result.entities),
        "geography": fit_geography(result.geography),
    }
