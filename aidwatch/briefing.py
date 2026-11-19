"""
Overview: one LLM-written article that sums up everything collected over a period.

The code decides the structure and the model only writes prose, so the article stays well formed and every
paragraph keeps its sources, even with a small local model:
  1. the period's best signals (a few per source, so one prolific source cannot fill it) are grouped by theme;
  2. for each theme, the model writes a heading and one paragraph from those signals, citing them as [n];
  3. a last call writes the title and a short summary from the sections.
Each [n] becomes a link to the original article when shown, and the numbered sources are listed beside the text.
Overviews are stored so visitors read them without an LLM call.

Human in the loop: an overview is written only from approved signals and saved as a draft. Visitors see it once an
admin publishes it, and a published overview is withdrawn if one of the signals it cites is no longer approved.
"""

import html
import json
import logging
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from aidwatch.config import AppConfig, load_config
from aidwatch.db import (
    get_briefing, get_briefings, get_item_by_id, get_items, get_latest_item_date, save_briefing, set_briefing_status,
)
from aidwatch.diversity import cap_per_source
from aidwatch.llm import LLMClient
from aidwatch.security import is_web_url, safe_markdown

logger = logging.getLogger("aidwatch.briefing")

# Periods an overview can cover: key -> label
BRIEFING_PERIODS = {"latest": "Latest day", "7d": "Last 7 days", "30d": "Last 30 days"}
MAX_SOURCES = 30          # signals in one overview (best scores first)
PER_SOURCE = 8            # at most this many from one source, so the overview covers several
MAX_SECTIONS = 5          # themes beyond this are merged into a last "Other developments" section
SUMMARY_CHARS = 350
OTHER_THEME = "Other developments"

_CITE_RE = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")


class SectionOutput(BaseModel):
    heading: str = Field(description="Short heading (under 8 words) naming the trend these signals show")
    text: str = Field(description="One paragraph of 3 to 5 sentences explaining what these signals mean together. "
                                  "Put the signal number in square brackets right after each fact, e.g. [4].")


class HeadOutput(BaseModel):
    title: str = Field(description="Headline of the whole overview, under 12 words, naming the main development")
    overview: str = Field(description="2 to 3 sentences summing up the period as a whole")


SECTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You write one section of a market and technology intelligence briefing for consultants.\n"
     "Reader's interests:\n{interest_profile}\n\n"
     "Using only the numbered signals given, write a short heading and ONE paragraph that explains what they show "
     "together and why it matters. Do not list them one by one.\n"
     "Put the signal number in square brackets right after each fact, e.g. \"Anthropic filed for an IPO [3].\"\n"
     "Only use the numbers given. Never invent facts, figures or companies; if a title is ambiguous, follow its "
     "summary. Neutral, precise business English.{reminder}"),
    ("human", "Theme: {theme}\nPeriod: {period}\n\nSignals:\n{signals}"),
])

HEAD_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are the editor of a market and technology intelligence briefing for consultants. Below are the sections "
     "of this period's briefing. Write its headline and a 2-3 sentence summary of what happened overall, naming "
     "the main trends. Only use what the sections say. Neutral, precise business English.{reminder}"),
    ("human", "Period: {period}\n\n{sections}"),
])


def resolve_window(period: str) -> Dict[str, Any]:
    """Map an overview period to get_items filters plus the dates it covers."""
    today = datetime.now()
    if period in ("7d", "30d"):
        days = 7 if period == "7d" else 30
        start = (today - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        return {"filters": {"date_from": start}, "date_from": start, "date_to": today.strftime("%Y-%m-%d")}
    latest = get_latest_item_date() or today.strftime("%Y-%m-%d")
    return {"filters": {"date": latest}, "date_from": latest, "date_to": latest}


def _pick_signals(filters: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Best approved signals of the window, at most PER_SOURCE per source (all web-search finds count as one)."""
    return cap_per_source(get_items(limit=MAX_SOURCES * 4, review_status="approved", sort="score", **filters),
                          MAX_SOURCES, PER_SOURCE)


def _group_by_theme(items: List[Dict[str, Any]]) -> List[Tuple[str, List[Dict[str, Any]]]]:
    """[(theme, items)], biggest themes first; the smallest are merged once there are more than MAX_SECTIONS."""
    groups = defaultdict(list)
    for it in items:
        groups[it.get("theme") or OTHER_THEME].append(it)
    ordered = sorted(groups.items(), key=lambda g: (-len(g[1]), -max(i["total_score"] for i in g[1])))
    if len(ordered) > MAX_SECTIONS:
        rest = [it for _, its in ordered[MAX_SECTIONS - 1:] for it in its]
        ordered = ordered[:MAX_SECTIONS - 1] + [(OTHER_THEME, rest)]
    # Newest first inside each section
    return [(theme, sorted(its, key=lambda i: str(i.get("published_at") or ""), reverse=True)) for theme, its in ordered]


def _signal_lines(numbered: List[Tuple[int, Dict[str, Any]]]) -> str:
    lines = []
    for n, it in numbered:
        summary = " ".join((it.get("summary") or "").split())[:SUMMARY_CHARS]
        published = str(it.get("published_at") or "")[:10]
        lines.append(f"[{n}] {it['title']} ({it['source_name']}, {published})\n    {summary}")
    return "\n".join(lines)


def _numbers_in(text: str) -> List[int]:
    return [int(n) for m in _CITE_RE.finditer(text or "") for n in re.split(r"\s*[,;]\s*", m.group(1))]


def _cited(text: str, numbers: List[int]) -> str:
    """Keep only citations of the given numbers, and append the ones the model did not put inline."""
    allowed = set(numbers)

    def keep(match: "re.Match") -> str:
        return "".join(f"[{x}]" for x in re.split(r"\s*[,;]\s*", match.group(1)) if int(x) in allowed)

    text = _CITE_RE.sub(keep, " ".join((text or "").split()))
    inline = set(_numbers_in(text))
    missing = [n for n in numbers if n not in inline]
    return text + (" " + "".join(f"[{n}]" for n in missing) if missing else "")


def generate_briefing(
    period: str = "latest",
    config: Optional[AppConfig] = None,
    llm: Optional[LLMClient] = None,
) -> Optional[Dict[str, Any]]:
    """Write the overview of a period from its approved signals and store it as a draft. Returns the saved row,
    or None when there is nothing approved to sum up or the model failed on every section."""
    period = period if period in BRIEFING_PERIODS else "latest"
    config = config or load_config()
    llm = llm or LLMClient()
    window = resolve_window(period)
    items = _pick_signals(window["filters"])
    if not items:
        logger.info(f"No signals for the {period} overview.")
        return None

    span = window["date_from"] if window["date_from"] == window["date_to"] else f"{window['date_from']} to {window['date_to']}"
    period_text = f"{BRIEFING_PERIODS[period]} ({span})"
    profile = config.interest_profile or "Market and technology developments relevant to consultants."

    sources: List[Dict[str, Any]] = []
    sections: List[Dict[str, Any]] = []
    models: List[str] = []
    for theme, group in _group_by_theme(items):
        numbered = [(len(sources) + k, it) for k, it in enumerate(group, start=1)]
        numbers = [n for n, _ in numbered]
        result = llm.structured(SECTION_PROMPT, SectionOutput, {
            "interest_profile": profile, "theme": theme, "period": period_text, "signals": _signal_lines(numbered),
        })
        if result:
            models.append(result.get("llm_model", ""))
            heading = " ".join((result.get("heading") or "").split()).lstrip("#").strip() or theme
            text = _cited(result.get("text", ""), numbers)
        else:
            # The model failed on this theme: keep the section, built from the signals' own titles
            logger.warning(f"Overview section '{theme}' could not be written; listing its signals instead.")
            heading, text = theme, " ".join(f"{it['title']}. [{n}]" for n, it in numbered)
        sections.append({"heading": heading, "text": text})
        sources.extend({**it, "section": heading} for it in group)

    if not models:
        logger.error(f"Could not write the {period} overview: every model failed.")
        return None

    head = llm.structured(HEAD_PROMPT, HeadOutput, {
        "period": period_text,
        "sections": "\n\n".join(f"## {s['heading']}\n{_CITE_RE.sub('', s['text'])}" for s in sections),
    }) or {}
    if head.get("llm_model"):
        models.append(head["llm_model"])

    briefing = {
        "period": period,
        "date_from": window["date_from"],
        "date_to": window["date_to"],
        "title": " ".join((head.get("title") or f"{BRIEFING_PERIODS[period]}: overview").split()).strip("# "),
        "overview": " ".join((head.get("overview") or "").split()),
        "body": "\n\n".join(f"## {s['heading']}\n\n{s['text']}" for s in sections),
        "sources_json": json.dumps([
            {"id": it["id"], "title": it["title"], "url": it["canonical_url"], "source": it["source_name"],
             "published_at": it.get("published_at"), "theme": it.get("theme"), "section": it["section"],
             "date_source": it.get("date_source"), "found_at": it.get("found_at")}
            for it in sources
        ]),
        "llm_model": ", ".join(dict.fromkeys(m for m in models if m)),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "status": "draft",
    }
    briefing["id"] = save_briefing(briefing)
    logger.info(f"Overview ({period}) written: {len(sections)} sections from {len(sources)} signals ({briefing['llm_model']}).")
    return briefing


def _cited_ids(briefing: Dict[str, Any]) -> set:
    try:
        return {s.get("id") for s in json.loads(briefing.get("sources_json") or "[]")}
    except ValueError:
        return set()


def unapproved_sources(briefing: Dict[str, Any]) -> List[int]:
    """Ids of the signals an overview cites that are not approved (any more)."""
    return [i for i in _cited_ids(briefing)
            if not (item := get_item_by_id(i)) or item.get("review_status") != "approved"]


def publish_briefing(briefing_id: int) -> bool:
    """Publish a draft. Refused (False) for a withdrawn overview, or one citing a signal that is not approved."""
    briefing = get_briefing(briefing_id)
    if not briefing or briefing.get("status") == "withdrawn" or unapproved_sources(briefing):
        return False
    set_briefing_status(briefing_id, "published")
    return True


def unpublish_briefing(briefing_id: int) -> None:
    set_briefing_status(briefing_id, "draft")


def withdraw_briefings_citing(item_id: int) -> int:
    """Withdraw published and draft overviews built on a signal that is no longer approved. Returns how many."""
    withdrawn = 0
    for b in get_briefings(limit=200, published_only=False):
        if b.get("status") == "withdrawn":
            continue
        if item_id in _cited_ids(b):
            set_briefing_status(b["id"], "withdrawn")
            withdrawn += 1
    if withdrawn:
        logger.info(f"Withdrew {withdrawn} overview(s) citing signal {item_id}, which is no longer approved.")
    return withdrawn


def _link_citations(rendered: str, sources: List[Dict[str, Any]]) -> str:
    """Turn [n] / [n, m] in rendered HTML into links to the cited articles. Unknown numbers are dropped."""
    def one(n: int) -> str:
        if not 1 <= n <= len(sources):
            return ""
        s = sources[n - 1]
        url = s.get("url", "")
        if not is_web_url(url):
            return ""
        title = html.escape(f"{s.get('title', '')} — {s.get('source', '')}", quote=True)
        return (f'<a class="cite" data-n="{n}" href="{html.escape(url, quote=True)}" target="_blank" '
                f'rel="noopener noreferrer" title="{title}">{n}</a>')

    def repl(match: "re.Match") -> str:
        return "".join(one(int(x)) for x in re.split(r"\s*[,;]\s*", match.group(1)))

    return _CITE_RE.sub(repl, rendered)


def render_briefing(briefing: Dict[str, Any]) -> Dict[str, Any]:
    """The stored overview plus its HTML (citations linked) and the parsed source list, for templates."""
    try:
        sources = json.loads(briefing.get("sources_json") or "[]")
    except ValueError:
        sources = []
    cited = set(_numbers_in(f"{briefing.get('overview', '')} {briefing.get('body', '')}"))
    for n, s in enumerate(sources, start=1):
        s["n"], s["cited"] = n, n in cited
    return {
        **briefing,
        "sources": sources,
        "overview_html": _link_citations(safe_markdown(briefing.get("overview", "")), sources),
        "body_html": _link_citations(safe_markdown(briefing.get("body", ""), ["tables"]), sources),
    }
