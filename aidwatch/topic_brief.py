"""
Topic briefs: a short cited note written on demand from whatever the feed shows (a search, a theme, a period),
to prepare a proposal, a client meeting or a post.

The code decides the structure and the model only writes prose:
  1. the best signals the filters show (rejected ones never; at most PER_SOURCE per source) are numbered [1]..[n];
  2. one call writes a title, a summary, key facts and talking points, citing those numbers;
  3. citations of numbers that were not given are dropped, and so is a key fact left without a citation, so every
     fact in a brief has a source.
Briefs are stored: a shared link or an export shows the same text without another model call, and the same filters
over the same signals reuse the stored brief.
"""

import html
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from langchain_core.prompts import ChatPromptTemplate
from markupsafe import Markup
from pydantic import BaseModel, Field

from aidwatch.citations import keep_citations, link_citations, numbers_in, source_entry
from aidwatch.config import AppConfig, load_config
from aidwatch.db import (
    count_topic_briefs_since, find_topic_brief, get_item_by_id, get_items, save_topic_brief,
)
from aidwatch.diversity import cap_per_source
from aidwatch.llm import LLMClient
from aidwatch.share import citation, citation_date

logger = logging.getLogger("aidwatch.topic_brief")

MAX_SIGNALS = 20          # signals given to the model (best scores first)
PER_SOURCE = 3            # at most this many from one source
SUMMARY_CHARS = 400
MAX_FACTS = 6
MAX_POINTS = 5
# Visitors may write this many new briefs an hour, all together (reused briefs do not count); admins have no limit
VISITOR_BRIEFS_PER_HOUR = 10

_BULLET = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.)])\s+")


class BriefOutput(BaseModel):
    title: str = Field(description="Title of the brief, under 12 words, naming the main development")
    summary: str = Field(description="3 to 5 sentences summing up what the signals show and why it matters. "
                                     "Put the signal number in square brackets right after each fact, e.g. [2].")
    key_facts: List[str] = Field(description="3 to 6 short factual statements (who did what, figures, dates), "
                                             "each ending with the number of its signal in brackets, e.g. [4]")
    talking_points: List[str] = Field(description="3 to 5 points a consultant could make to a client or in a post, "
                                                  "citing the signals they rest on, e.g. [1][3]")


BRIEF_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You prepare a short brief for consultants, from numbered news signals.\n"
     "Reader's interests:\n{interest_profile}\n\n"
     "Using only the signals given, write a title, a summary, key facts and talking points.\n"
     "Put the signal number in square brackets right after each fact, e.g. \"The ECB published its guide [3].\"\n"
     "Only use the numbers given. Never invent facts, figures, dates or companies; if a title is ambiguous, "
     "follow its summary. Talking points say what it means for clients and what they could do, without new facts. "
     "Neutral, precise business prose.{reminder}"),
    ("human", "Topic: {topic}\n\nSignals:\n{signals}"),
])


def pick_signals(item_args: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The best signals the feed shows for these filters, one per story, at most PER_SOURCE per source."""
    args = {**item_args, "hide_rejected": True, "one_per_story": True}
    args.pop("review_status", None)
    return cap_per_source(get_items(limit=MAX_SIGNALS * 4, sort="score", **args), MAX_SIGNALS, PER_SOURCE)


def _signal_lines(items: List[Dict[str, Any]]) -> str:
    lines = []
    for n, it in enumerate(items, start=1):
        summary = " ".join((it.get("summary") or "").split())[:SUMMARY_CHARS]
        lines.append(f"[{n}] {it['title']} ({it['source_name']}, {citation_date(it)})\n    {summary}")
        if it.get("client_implication"):
            lines.append(f"    For clients: {' '.join(it['client_implication'].split())[:SUMMARY_CHARS]}")
    return "\n".join(lines)


def _clean_list(values: Any, allowed: List[int], limit: int, need_citation: bool) -> List[str]:
    """Bullets without their list markers or foreign citations; with need_citation, uncited ones are dropped."""
    kept = []
    for value in values if isinstance(values, list) else []:
        text = keep_citations(_BULLET.sub("", str(value)), allowed).strip()
        if text and (numbers_in(text) or not need_citation):
            kept.append(text)
    return kept[:limit]


def visitor_limit_reached(now: Optional[datetime] = None) -> bool:
    since = ((now or datetime.now()) - timedelta(hours=1)).isoformat(timespec="seconds")
    return count_topic_briefs_since("visitor", since) >= VISITOR_BRIEFS_PER_HOUR


def generate_brief(
    filters: Dict[str, str],
    item_args: Dict[str, Any],
    label: str,
    created_by: str = "visitor",
    rewrite: bool = False,
    config: Optional[AppConfig] = None,
    llm: Optional[LLMClient] = None,
) -> Dict[str, Any]:
    """Write (or reuse) the brief of what these filters show.

    `filters` are the feed's cleaned filters (kept to link back to the same view), `item_args` the matching
    get_items arguments, `label` their description. Returns {"brief": row} or {"error": code}, where code is
    "empty" (no signal shown), "limit" (visitors' hourly limit) or "failed" (every model failed).
    """
    items = pick_signals(item_args)
    if not items:
        return {"error": "empty"}
    filters_json = json.dumps(filters, sort_keys=True)
    source_ids = ",".join(str(it["id"]) for it in items)
    if not rewrite:
        existing = find_topic_brief(filters_json, source_ids)
        if existing:
            return {"brief": existing, "reused": True}
    if created_by == "visitor" and visitor_limit_reached():
        return {"error": "limit"}

    config = config or load_config()
    llm = llm or LLMClient(output_language=config.output_language)
    profile = config.interest_profile or "Market and technology developments relevant to consultants."
    result = llm.structured(BRIEF_PROMPT, BriefOutput, {
        "interest_profile": profile, "topic": label, "signals": _signal_lines(items),
    })
    numbers = list(range(1, len(items) + 1))
    summary = keep_citations((result or {}).get("summary", ""), numbers)
    facts = _clean_list((result or {}).get("key_facts"), numbers, MAX_FACTS, need_citation=True)
    points = _clean_list((result or {}).get("talking_points"), numbers, MAX_POINTS, need_citation=False)
    if not result or not (summary or facts):
        logger.error(f"Could not write the brief '{label}': every model failed or gave nothing usable.")
        return {"error": "failed"}

    brief = {
        "label": label,
        "filters_json": filters_json,
        "source_ids": source_ids,
        "title": " ".join((result.get("title") or label).split()).strip("# ") or label,
        "summary": summary,
        "facts_json": json.dumps(facts, ensure_ascii=False),
        "points_json": json.dumps(points, ensure_ascii=False),
        "sources_json": json.dumps([source_entry(it) for it in items], ensure_ascii=False),
        "llm_model": result.get("llm_model", ""),
        "created_by": created_by,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    brief["id"] = save_topic_brief(brief)
    logger.info(f"Brief '{label}' written from {len(items)} signals ({brief['llm_model']}).")
    return {"brief": brief}


def _loads(value: Optional[str], default: Any) -> Any:
    try:
        return json.loads(value) if value else default
    except ValueError:
        return default


def _linked(text: str, sources: List[Dict[str, Any]]) -> Markup:
    return Markup(link_citations(html.escape(text, quote=False), sources))


def to_markdown(brief: Dict[str, Any], sources: List[Dict[str, Any]], facts: List[str], points: List[str]) -> str:
    """The brief as Markdown, with its numbered sources as citations: ready to paste or attach."""
    lines = [f"# {brief['title']}", "", f"*{brief['label']} · written {str(brief['created_at'])[:10]} by AI from "
             f"{len(sources)} signals. Check the sources before you quote it.*", "", brief.get("summary") or ""]
    if facts:
        lines += ["", "## Key facts", ""] + [f"- {f}" for f in facts]
    if points:
        lines += ["", "## Talking points", ""] + [f"- {p}" for p in points]
    lines += ["", "## Sources", ""] + [f"{s['n']}. {citation(s)}" for s in sources]
    return "\n".join(lines).strip() + "\n"


def render_brief(brief: Dict[str, Any]) -> Dict[str, Any]:
    """The stored brief plus its parsed parts, citations linked, and its Markdown export, for templates."""
    sources = _loads(brief.get("sources_json"), [])
    facts = _loads(brief.get("facts_json"), [])
    points = _loads(brief.get("points_json"), [])
    cited = set(numbers_in(" ".join([brief.get("summary") or "", *facts, *points])))
    for n, s in enumerate(sources, start=1):
        current = get_item_by_id(s.get("id")) if s.get("id") else None
        # A signal rejected in review (or deleted) since the brief was written
        s.update(n=n, cited=n in cited, removed=not current or current.get("review_status") == "rejected")
    return {
        **brief,
        "filters": _loads(brief.get("filters_json"), {}),
        "sources": sources,
        "facts": [_linked(f, sources) for f in facts],
        "points": [_linked(p, sources) for p in points],
        "summary_html": _linked(brief.get("summary") or "", sources),
        "removed_count": sum(1 for s in sources if s["removed"]),
        "markdown": to_markdown(brief, sources, facts, points),
    }
