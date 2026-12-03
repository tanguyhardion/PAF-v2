"""
The feed's "Recommended" order (its default sort). It is worked out when the feed loads and never changes the
stored score, which stays what the AI and the source say (scorer.py).

    rank  = score × 0.5 ^ (age in days / HALF_LIFE_DAYS) + boost
    boost = VOTE_POINTS per net Useful vote
          + FLAG_POINTS per next-step flag ("I'd write about it", "Worth digging into", "I have info")
          + CLICK_POINTS × log2(1 + readers who opened the original article)
          + VIEW_POINTS × log2(1 + readers who opened the signal in the app),
            held within ±MAX_BOOST

- **Age:** the score fades by half every HALF_LIFE_DAYS, counted from today, so old articles sink. An undated
  article counts as HALF_LIFE_DAYS old: it must never look new.
- **The team:** Useful votes weigh most; clicks through to the original article more than views in the app.
  Clicks and views grow slowly (log2), so what is already popular does not stay on top just for being seen.
  A signal more readers found Not useful sinks, but stays in the feed.
"""

import math
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

HALF_LIFE_DAYS = 14.0
VOTE_POINTS = 8.0
FLAG_POINTS = 4.0
CLICK_POINTS = 4.0
VIEW_POINTS = 1.5
MAX_BOOST = 25.0


def age_days(item: Dict[str, Any], now: Optional[datetime] = None) -> float:
    """Days since the article was published (0 for a future date), HALF_LIFE_DAYS when the date is unknown."""
    if item.get("date_source") == "unknown" or not item.get("published_at"):
        return HALF_LIFE_DAYS
    try:
        published = datetime.fromisoformat(str(item["published_at"]).replace("Z", "+00:00"))
    except ValueError:
        return HALF_LIFE_DAYS
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - published).total_seconds() / 86400.0)


def boost(counts: Optional[Dict[str, int]]) -> float:
    """Points the team's reading and votes add (or take away), within ±MAX_BOOST."""
    c = counts or {}
    net = int(c.get("likes") or 0) - int(c.get("dislikes") or 0)
    points = (VOTE_POINTS * net
              + FLAG_POINTS * int(c.get("flags") or 0)
              + CLICK_POINTS * math.log2(1 + int(c.get("clicks") or 0))
              + VIEW_POINTS * math.log2(1 + int(c.get("views") or 0)))
    return max(-MAX_BOOST, min(MAX_BOOST, points))


def rank(item: Dict[str, Any], counts: Optional[Dict[str, int]] = None, now: Optional[datetime] = None) -> float:
    """The signal's place in the Recommended order: higher comes first."""
    fade = 0.5 ** (age_days(item, now) / HALF_LIFE_DAYS)
    return round(float(item.get("total_score") or 0) * fade + boost(counts), 2)


def order(rows: Iterable[Dict[str, Any]], counts: Dict[int, Dict[str, int]],
          now: Optional[datetime] = None) -> List[int]:
    """The ids of `rows` (id, total_score, published_at, date_source) in Recommended order; ties: newest id first."""
    now = now or datetime.now(timezone.utc)
    ranked = [(rank(r, counts.get(int(r["id"])), now), int(r["id"])) for r in rows]
    return [item_id for _, item_id in sorted(ranked, key=lambda t: (-t[0], -t[1]))]
