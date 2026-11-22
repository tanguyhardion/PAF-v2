"""
Stories: the same news covered by several sources, grouped so it shows and counts once.

A new signal is matched against the signals published within WINDOW_DAYS of it, in two steps:
  1. a shortlist without AI: titles sharing most of their words, or at least two of the same organisations
     (`entities`) within ENTITY_DAYS, which also catches one story told in two languages;
  2. a short AI check ("same news event?") on the best few, so two different stories about one company stay apart.
A match puts both signals in one story (`items.story_id`). The story's lead, shown in the feed and counted by
briefs and overviews, is its best signal (db.base.STORY_LEAD_ORDER). Admins can merge and split by hand.

Group older signals once with:  python -m aidwatch.stories --db <copy of aidwatch.db>
"""

import argparse
import json
import logging
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from aidwatch.db import get_item_by_id, get_items_for_grouping, get_story_candidates, get_story_members, set_story

logger = logging.getLogger("aidwatch.stories")

WINDOW_DAYS = 7         # how far apart two articles about one story can be published
ENTITY_DAYS = 3         # matching on organisations alone needs articles this close
MIN_SHARED_WORDS = 3    # a title match needs this many shared words...
MIN_WORD_OVERLAP = 0.6  # ...making up this share of the shorter title
MIN_SHARED_ENTITIES = 2
MAX_CHECKS = 3          # AI checks at most per new signal

# Words that say nothing about the story (English, French, German), dropped before comparing titles
STOPWORDS = set("""
the and for with from into over about after under its their this that what how why new will more than are has have
les des une pour dans sur avec par aux ses qui que est son sont plus nouvelle nouveau
der die das und mit fur von den dem ein eine auf ist sich zum zur bei
""".split())


class SameStoryOutput(BaseModel):
    same_story: bool = Field(description="True only if both articles report the same news event")


SAME_STORY_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You compare two news articles. Answer true only if both report the same news event (the same announcement, "
     "deal, ruling, release or incident), even if written in different languages or from different angles. "
     "Answer false if they are only about the same company, topic or trend.{reminder}"),
    ("human", "Article A ({a_source}): {a_title}\n{a_summary}\n\nArticle B ({b_source}): {b_title}\n{b_summary}"),
])


# ── Matching ────────────────────────────────────────────────────────────────

def fold(text: str) -> str:
    """Lower case without accents: "Société Générale" -> "societe generale"."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def title_words(title: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", fold(title)) if len(w) >= 3 and w not in STOPWORDS}


def entity_keys(entities: Any) -> set:
    """The organisations a signal is about (its `entities`, a JSON list), folded for comparison."""
    if isinstance(entities, str):
        try:
            entities = json.loads(entities or "[]")
        except ValueError:
            entities = []
    return {fold(e).strip() for e in entities or [] if isinstance(e, str) and e.strip()}


def _when(item: Dict[str, Any]) -> Optional[datetime]:
    try:
        dt = datetime.fromisoformat(str(item.get("published_at") or ""))
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def days_apart(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    da, db = _when(a), _when(b)
    return abs((da - db).total_seconds()) / 86400 if da and db else float("inf")


def story_key(item: Dict[str, Any]) -> str:
    return item.get("story_id") or f"i{item['id']}"


def match_strength(item: Dict[str, Any], other: Dict[str, Any]) -> float:
    """How alike two signals look without AI: 0 when they should not even be checked."""
    gap = days_apart(item, other)
    if gap > WINDOW_DAYS:
        return 0.0
    a, b = title_words(item.get("title", "")), title_words(other.get("title", ""))
    shared = len(a & b)
    overlap = shared / min(len(a), len(b)) if a and b else 0.0
    entities = len(entity_keys(item.get("entities")) & entity_keys(other.get("entities")))
    by_title = shared >= MIN_SHARED_WORDS and overlap >= MIN_WORD_OVERLAP
    by_entities = entities >= MIN_SHARED_ENTITIES and gap <= ENTITY_DAYS
    return overlap + 0.25 * entities if by_title or by_entities else 0.0


def shortlist(item: Dict[str, Any], pool: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The few signals worth an AI check, best first, one per story."""
    best: Dict[str, tuple] = {}
    for other in pool:
        if other["id"] == item.get("id") or other.get("canonical_url") == item.get("canonical_url"):
            continue
        strength = match_strength(item, other)
        key = story_key(other)
        if strength > 0 and strength > best.get(key, (0, None))[0]:
            best[key] = (strength, other)
    ranked = sorted(best.values(), key=lambda pair: -pair[0])
    return [other for _, other in ranked[:MAX_CHECKS]]


def is_same_story(llm: Any, a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """The AI check. No answer (no model, an error) counts as no: signals are only grouped when sure."""
    try:
        result = llm.structured(SAME_STORY_PROMPT, SameStoryOutput, {
            "a_source": a.get("source_name") or "", "a_title": a.get("title") or "", "a_summary": a.get("summary") or "",
            "b_source": b.get("source_name") or "", "b_title": b.get("title") or "", "b_summary": b.get("summary") or "",
        })
    except Exception as e:
        logger.warning(f"Story check failed for signals {a.get('id')} and {b.get('id')}: {e}")
        return False
    return bool(result and result.get("same_story"))


def _new_story_id() -> str:
    return uuid.uuid4().hex[:12]


def _join(item: Dict[str, Any], other: Dict[str, Any]) -> str:
    """Put `item` in `other`'s story, starting one if `other` has none. Both dicts are updated too."""
    story = other.get("story_id") or _new_story_id()
    if not other.get("story_id"):
        set_story([other["id"]], story)
        other["story_id"] = story
    set_story([item["id"]], story)
    item["story_id"] = story
    return story


def group_item(item: Dict[str, Any], llm: Any, pool: Optional[List[Dict[str, Any]]] = None) -> Optional[str]:
    """Match a stored signal against recent ones and join the first confirmed story. Returns its story id, or None."""
    if pool is None:
        when = _when(item) or datetime.now()
        pool = get_story_candidates((when - timedelta(days=WINDOW_DAYS)).date().isoformat(),
                                    (when + timedelta(days=WINDOW_DAYS + 1)).date().isoformat(), item["id"])
    for other in shortlist(item, pool):
        if is_same_story(llm, item, other):
            return _join(item, other)
    return None


# ── Admin corrections ───────────────────────────────────────────────────────

def _drop_if_alone(story_id: Optional[str]) -> None:
    """A story left with a single signal is no story: that signal stands alone again."""
    if story_id:
        members = get_story_members([story_id])
        if len(members) == 1:
            set_story([members[0]["id"]], None)


def merge(item_id: int, into_id: int) -> Optional[str]:
    """Move one signal into another signal's story (starting it if needed). Returns the story id."""
    item, target = get_item_by_id(item_id), get_item_by_id(into_id)
    if not item or not target or item_id == into_id:
        return None
    if item.get("story_id") and item["story_id"] == target.get("story_id"):
        return item["story_id"]
    previous = item.get("story_id")
    story = _join(item, target)
    _drop_if_alone(previous)
    return story


def split(item_id: int) -> None:
    """Take one signal out of its story."""
    item = get_item_by_id(item_id)
    if item and item.get("story_id"):
        set_story([item_id], None)
        _drop_if_alone(item["story_id"])


# ── Reading ─────────────────────────────────────────────────────────────────

def attach_coverage(items: List[Dict[str, Any]], include_rejected: bool = False) -> List[Dict[str, Any]]:
    """Give each signal `coverage`: the other signals of its story (rejected ones only if asked), lead first."""
    members = get_story_members(list({i["story_id"] for i in items if i.get("story_id")}))
    for item in items:
        item["coverage"] = [
            m for m in members
            if item.get("story_id") and m["story_id"] == item["story_id"] and m["id"] != item["id"]
            and (include_rejected or m["review_status"] != "rejected")
        ]
    return items


def _lead_rank(item: Dict[str, Any]) -> tuple:
    return (-(item.get("tier_score") or 0), -(item.get("total_score") or 0), str(item.get("published_at") or ""),
            item["id"])


def one_per_story(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Only each story's lead among `items`, in their order (the SQL equivalent is get_items(one_per_story=True))."""
    leads: Dict[str, Dict[str, Any]] = {}
    for item in items:
        key = story_key(item)
        if key not in leads or _lead_rank(item) < _lead_rank(leads[key]):
            leads[key] = item
    keep = {id(i) for i in leads.values()}
    return [i for i in items if id(i) in keep]


# ── One-off grouping of signals stored before stories existed ──────────────

def group_existing(llm: Any) -> int:
    """Match every signal not yet in a story against the earlier ones. Returns how many joined a story."""
    seen: List[Dict[str, Any]] = []
    grouped = 0
    for item in get_items_for_grouping():
        if not item.get("story_id"):
            pool = [s for s in seen if days_apart(item, s) <= WINDOW_DAYS]
            if group_item(item, llm, pool):
                grouped += 1
        seen.append(item)
    return grouped


def main() -> None:
    parser = argparse.ArgumentParser(description="Group the stored signals that cover the same story.")
    parser.add_argument("--db", required=True, help="SQLite database to update (test on a copy first)")
    args = parser.parse_args()
    from aidwatch.config import load_config
    from aidwatch.db import init_db
    from aidwatch.llm import LLMClient
    init_db(args.db)
    cfg = load_config("config.yaml")
    grouped = group_existing(LLMClient(output_language=cfg.output_language))
    print(f"{grouped} signals joined a story.")


if __name__ == "__main__":
    main()
