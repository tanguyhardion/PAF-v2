import os
from pathlib import Path
from typing import List, Dict, Optional, Tuple
import yaml
from pydantic import BaseModel, Field

# Kinds of source, so views can group them (e.g. what competitors publish)
SOURCE_CATEGORIES = ["Vendor", "Competitor", "Regulator", "Media", "Research", "Other"]

# What each source tier means, as shown in the app (the keys are what config.yaml stores)
TIER_LABELS = {"tier_1": "Primary", "tier_2": "Established", "tier_3": "Other"}
TIER_HINTS = {
    "tier_1": "Official and first-hand: regulators, vendors' own news, leading research",
    "tier_2": "Reputable media and firms",
    "tier_3": "Aggregators and sites found by search",
}


def tier_label(tier: str) -> str:
    """"tier_1" -> "Primary"; an unknown key is shown as is, made readable ("tier_9" -> "Tier 9")."""
    return TIER_LABELS.get(tier or "", (tier or "").replace("_", " ").capitalize())

DEFAULT_MAX_AGE_DAYS = 7

# Languages the AI can write in (summaries, rationales, overviews, briefs, proposals). Tags stay as configured
OUTPUT_LANGUAGES = ["English", "French", "German", "Dutch"]


class RSSSource(BaseModel):
    """A feed, or a web page listing articles (its advertised feed or its article links are used)."""
    name: str
    url: str
    tier: str = "tier_2"
    category: str = ""
    enabled: bool = True   # off: kept in the list but not fetched
    max_age_days: Optional[int] = Field(default=None, ge=1, le=365)   # None: AppConfig.max_age_days

class SearchQuerySource(BaseModel):
    query: str
    name: str
    tier: str = "tier_2"   # no longer used: results get their site's tier (see IngestionPipeline.fetch_duckduckgo_items)
    max_results: int = 5
    enabled: bool = True
    max_age_days: Optional[int] = Field(default=None, ge=1, le=365)   # None: AppConfig.max_age_days

class SourcesConfig(BaseModel):
    rss: List[RSSSource] = Field(default_factory=list)
    search_queries: List[SearchQuerySource] = Field(default_factory=list)

class ScheduleConfig(BaseModel):
    hour: int = 7
    minute: int = 0

class WeightsConfig(BaseModel):
    tier: float = 0.30
    relevance: float = 0.50
    recency: float = 0.20

class ProspectTarget(BaseModel):
    """A named company to watch."""
    name: str
    website: str = ""
    industry: str = ""
    country: str = ""          # ISO 3166-1 alpha-2, e.g. "FR"
    rss: List[str] = Field(default_factory=list)


class ConsultingOffer(BaseModel):
    """A service line the firm can actually deliver; proposals are matched against these."""
    name: str
    description: str = ""


# Signal keywords in the language of a country's news (the language of its search region, see prospects.COUNTRIES).
# English, and any language not listed, uses ProspectsConfig.signal_keywords
DEFAULT_KEYWORDS_BY_LANGUAGE = {
    "fr": "investissement OR acquisition OR rachat OR levée de fonds OR transformation OR numérique OR données OR recrutement",
    "de": "Investition OR Übernahme OR Finanzierung OR Transformation OR Digitalisierung OR Daten OR Expansion",
    "nl": "investering OR overname OR financiering OR transformatie OR digitalisering OR data OR uitbreiding",
}

TENDER_SOURCES = {"ted": "TED (EU tenders)", "boamp": "BOAMP (France)"}

# Common procurement vocabulary codes for IT, data and consulting services
DEFAULT_TENDER_CPV = [
    "72000000", "72200000", "72220000", "72222300", "72300000", "72310000", "72316000", "72320000",
    "72600000", "79400000", "79410000", "79411000",
]


class TendersConfig(BaseModel):
    """Public tenders from public buyers in the Prospect Watch countries (see aidwatch/tenders.py)."""
    enabled: bool = False
    sources: List[str] = Field(default_factory=lambda: list(TENDER_SOURCES))
    # TED is searched by CPV code (any language); BOAMP by these French words
    cpv: List[str] = Field(default_factory=lambda: list(DEFAULT_TENDER_CPV))
    keywords: str = ("données OR intelligence artificielle OR data OR décisionnel OR transformation numérique "
                     "OR système d'information OR conseil")
    max_results: int = Field(default=20, ge=1, le=100)   # per source and run


class ProspectsConfig(BaseModel):
    enabled: bool = False
    # Discovery: find companies in these industries and countries (ISO alpha-2 codes)
    industries: List[str] = Field(default_factory=list)
    countries: List[str] = Field(default_factory=list)
    targets: List[ProspectTarget] = Field(default_factory=list)
    offers: List[ConsultingOffer] = Field(default_factory=list)
    # Words appended to news searches to surface need signals
    signal_keywords: str = "investment OR acquisition OR expansion OR transformation OR digital OR hiring"
    keywords_by_language: Dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_KEYWORDS_BY_LANGUAGE))
    # Companies or words to ignore: a result whose title contains one, or about such a company, is skipped
    exclude: List[str] = Field(default_factory=list)
    tenders: TendersConfig = Field(default_factory=TendersConfig)
    max_results_per_query: int = 5
    lookback_days: int = 14
    min_confidence: int = 50          # signals below this are not used for proposals
    retention_days: int = 365         # signals and proposals older than this are deleted


class NewsletterConfig(BaseModel):
    # Addresses a sent issue goes to (one message each)
    recipients: List[str] = Field(default_factory=list)


class AppConfig(BaseModel):
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    weights: WeightsConfig = Field(default_factory=WeightsConfig)
    tiers: Dict[str, int] = Field(default_factory=lambda: {"tier_1": 100, "tier_2": 70, "tier_3": 40})
    # Freshness (the recency score) falls from 100 to 0 over this many hours
    max_age_hours: int = Field(default=48, ge=1)
    # Articles older than this are skipped, unless their source sets its own max age
    max_age_days: int = Field(default=DEFAULT_MAX_AGE_DAYS, ge=1, le=365)
    interest_profile: str = ""
    output_language: str = "English"   # one of OUTPUT_LANGUAGES
    themes: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    prospects: ProspectsConfig = Field(default_factory=ProspectsConfig)
    newsletter: NewsletterConfig = Field(default_factory=NewsletterConfig)
    # Show the committed sample database (demo/demo.db) instead of the real one; runs keep using the real one
    demo_database: bool = False
    # Show the Prospect Watch module (its page, menu entries and Run now choices). Off: hidden everywhere in the app
    # and the static site, while the daily run still follows prospects.enabled
    show_prospects: bool = False

# The parsed YAML of each config file read, with the text it was parsed from. Pages call load_config several times
# and parsing is most of their server time, so the file is read each time (cheap) but parsed only when its text
# changed (a save from Settings, an edit by hand). Each call still returns its own AppConfig, built from the data.
_parsed: Dict[str, Tuple[str, dict]] = {}


def load_config(config_path: Optional[str] = None) -> AppConfig:
    if not config_path:
        config_path = os.getenv("CONFIG_PATH", "config.yaml")

    path = Path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"Configuration file not found at: {path.resolve()}")

    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    key = os.path.abspath(path)
    cached = _parsed.get(key)
    if cached is None or cached[0] != text:
        cached = (text, yaml.safe_load(text) or {})
        _parsed[key] = cached
    return AppConfig(**cached[1])

def save_config(config: AppConfig, config_path: Optional[str] = None) -> None:
    """Save an AppConfig instance to the yaml configuration file, backing up existing file first."""
    import shutil
    
    if not config_path:
        config_path = os.getenv("CONFIG_PATH", "config.yaml")
        
    path = Path(config_path)
    
    # Create backup if exists
    if path.is_file():
        backup_path = path.with_suffix(".yaml.bak")
        shutil.copy2(path, backup_path)
        
    data = config.model_dump()
    
    # Custom representer for multi-line string to format cleanly in YAML
    class IndentedDumper(yaml.SafeDumper):
        pass

    def str_presenter(dumper, data):
        if "\n" in data:
            return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
        return dumper.represent_scalar('tag:yaml.org,2002:str', data)

    IndentedDumper.add_representer(str, str_presenter)
    
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, Dumper=IndentedDumper, sort_keys=False, default_flow_style=False, allow_unicode=True)



# ── Prospect Watch text formats (used by the Settings form) ────────────────

def parse_targets(text: str) -> List[ProspectTarget]:
    """One per line: Name | website | industry | country | feed URLs (comma-separated)."""
    targets = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if not parts or not parts[0]:
            continue
        parts += [""] * (5 - len(parts))
        targets.append(ProspectTarget(
            name=parts[0], website=parts[1], industry=parts[2], country=parts[3].upper(),
            rss=[u.strip() for u in parts[4].split(",") if u.strip()],
        ))
    return targets


def format_targets(targets: List[ProspectTarget]) -> str:
    return "\n".join(
        " | ".join([t.name, t.website, t.industry, t.country, ", ".join(t.rss)]).rstrip(" |")
        for t in targets
    )


def parse_offers(text: str) -> List[ConsultingOffer]:
    """One per line: Name | description."""
    offers = []
    for line in text.splitlines():
        name, _, description = line.partition("|")
        if name.strip():
            offers.append(ConsultingOffer(name=name.strip(), description=description.strip()))
    return offers


def format_offers(offers: List[ConsultingOffer]) -> str:
    return "\n".join(f"{o.name} | {o.description}" if o.description else o.name for o in offers)


def parse_countries(text: str) -> List[str]:
    return [c.strip().upper() for c in text.replace("\n", ",").split(",") if c.strip()]


def parse_language_keywords(text: str) -> Dict[str, str]:
    """One per line: language code | keywords, e.g. "fr | investissement OR rachat"."""
    result = {}
    for line in text.splitlines():
        lang, _, words = line.partition("|")
        lang = lang.strip().lower()
        if lang and words.strip():
            result[lang] = words.strip()
    return result


def format_language_keywords(keywords: Dict[str, str]) -> str:
    return "\n".join(f"{lang} | {words}" for lang, words in keywords.items())


def parse_cpv(text: str) -> List[str]:
    """CPV codes separated by commas, spaces or lines; the check digit ("72000000-5") is dropped."""
    codes = []
    for token in text.replace(",", " ").split():
        code = token.split("-")[0].strip()
        if code.isdigit() and len(code) == 8 and code not in codes:
            codes.append(code)
    return codes
