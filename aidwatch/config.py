import os
from pathlib import Path
from typing import List, Dict, Any, Optional
import yaml
from pydantic import BaseModel, Field

class RSSSource(BaseModel):
    name: str
    url: str
    tier: str = "tier_2"

class SearchQuerySource(BaseModel):
    query: str
    name: str
    tier: str = "tier_2"
    max_results: int = 5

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

class AppConfig(BaseModel):
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    weights: WeightsConfig = Field(default_factory=WeightsConfig)
    tiers: Dict[str, int] = Field(default_factory=lambda: {"tier_1": 100, "tier_2": 70, "tier_3": 40})
    interest_profile: str = ""
    themes: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    sources: SourcesConfig = Field(default_factory=SourcesConfig)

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

