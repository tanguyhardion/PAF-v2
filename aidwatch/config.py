import os
from pathlib import Path
from typing import List, Dict, Optional
import yaml
from pydantic import BaseModel, Field

# Kinds of source, so views can group them (e.g. what competitors publish)
SOURCE_CATEGORIES = ["Vendor", "Competitor", "Regulator", "Media", "Research", "Other"]


class RSSSource(BaseModel):
    """A feed, or a web page listing articles (its advertised feed or its article links are used)."""
    name: str
    url: str
    tier: str = "tier_2"
    category: str = ""
    enabled: bool = True   # off: kept in the list but not fetched

class SearchQuerySource(BaseModel):
    query: str
    name: str
    tier: str = "tier_2"   # no longer used: results get their site's tier (see IngestionPipeline.fetch_duckduckgo_items)
    max_results: int = 5
    enabled: bool = True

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


class ProspectsConfig(BaseModel):
    enabled: bool = False
    # Discovery: find companies in these industries and countries (ISO alpha-2 codes)
    industries: List[str] = Field(default_factory=list)
    countries: List[str] = Field(default_factory=list)
    targets: List[ProspectTarget] = Field(default_factory=list)
    offers: List[ConsultingOffer] = Field(default_factory=list)
    # Words appended to news searches to surface need signals
    signal_keywords: str = "investment OR acquisition OR expansion OR transformation OR digital OR hiring"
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
    max_age_hours: int = Field(default=48, ge=1)   # articles older than this are skipped; recency decays to 0 at this age
    interest_profile: str = ""
    themes: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)
    prospects: ProspectsConfig = Field(default_factory=ProspectsConfig)
    newsletter: NewsletterConfig = Field(default_factory=NewsletterConfig)

def load_config(config_path: Optional[str] = None) -> AppConfig:
    if not config_path:
        config_path = os.getenv("CONFIG_PATH", "config.yaml")
    
    path = Path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"Configuration file not found at: {path.resolve()}")
    
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    
    return AppConfig(**data)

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
