"""
Reader feedback on signals: "Useful" / "Not useful" votes, views and clicks through to the original article.

- **Votes:** a logged-in user (or the admin) marks a signal Useful or Not useful, one vote each; voting the same
  way again takes the vote back. Visitors are asked to log in. Stored as +1 / -1 and counted as `likes` /
  `dislikes`; the app only ever shows the words of VOTE_CHOICES.
- **Views:** a signal's detail view or page counts one view per viewer: the user name when logged in, otherwise
  a random key kept in the visitor's session. A visitor gets that key on their first page (`remember_visitor`) and
  counts from the next request that brings it back, so clients that keep no cookie (bots, link previews), which
  would be a new visitor on every request, never count. Nor do prefetches. The static site's build counts nothing.
- **Clicks through:** links to the original article go through `/go/<id>` (`article_href`), which counts one click
  per viewer, then redirects to the publisher. The static site links straight to the article.
- **Recommended:** the feed's default order uses votes, clicks and views (ranking.py); the score never changes.
- **Score:** `net` (useful minus not useful) orders the feed's "Most useful" sort; `approval` is the share of
  Useful among votes, shown once a signal has any. Review shows both, to help decide what to reject.
"""

import secrets
from typing import Any, Dict, List, Optional

from fastapi import Request

from aidwatch.auth import current_username
from aidwatch.db import get_feedback_counts, get_vote, record_click, record_view

VOTES = {"up": 1, "down": -1, "clear": 0}
# The two buttons, as every template shows them (one list, so the words and icons stay the same everywhere):
# key posted, stored value, icon (lucide), label, and the `feedback` count it shows
VOTE_CHOICES = [
    {"key": "up", "value": 1, "icon": "lightbulb", "label": "Useful", "count": "likes"},
    {"key": "down", "value": -1, "icon": "lightbulb-off", "label": "Not useful", "count": "dislikes"},
]
EMPTY = {"likes": 0, "dislikes": 0, "views": 0, "clicks": 0, "flags": 0}


def summarise(counts: Dict[str, int]) -> Dict[str, Any]:
    """Counts plus the derived net and approval (None while nobody has voted)."""
    c = {**EMPTY, **counts}
    votes = c["likes"] + c["dislikes"]
    return {**c, "net": c["likes"] - c["dislikes"], "approval": round(100 * c["likes"] / votes) if votes else None}


def attach_feedback(items: List[Dict[str, Any]], username: Optional[str] = None) -> List[Dict[str, Any]]:
    """Add `feedback` to each signal, its next-step flags (`steps`, next_steps.py), its Recommended `rank`
    (ranking.py), and `my_vote` (1, -1 or 0) and `my_steps` when a user is given."""
    from aidwatch.next_steps import attach_steps
    from aidwatch.ranking import rank
    attach_steps(items, username)
    counts = get_feedback_counts([int(i["id"]) for i in items])
    for item in items:
        item["feedback"] = summarise(counts.get(int(item["id"]), {}))
        item["rank"] = rank(item, item["feedback"])
        if username:
            item["my_vote"] = get_vote(int(item["id"]), username)
    return items


def remember_visitor(request: Request) -> None:
    """Called by the request guard (web/app.py) on every page request. A visitor without a key gets one, kept in the
    session cookie; one whose browser brought it back is marked as returning, which is what lets them count."""
    if current_username(request):
        return
    if request.session.get("viewer"):
        request.state.returning_visitor = True
    else:
        request.session["viewer"] = secrets.token_urlsafe(12)


# Browsers mark a request made ahead of time, in case the link is followed, with one of these headers
PREFETCH_HEADERS = {"sec-purpose": "prefetch", "purpose": "prefetch", "x-moz": "prefetch"}


def viewer_key(request: Request) -> Optional[str]:
    """Who is viewing: "user:<name>" when logged in, "visitor:<key>" for a visitor whose browser brought back the key
    of an earlier page, None for anything not to count (a client that keeps no cookie, a prefetch)."""
    if any(value in request.headers.get(name, "").lower() for name, value in PREFETCH_HEADERS.items()):
        return None
    username = current_username(request)
    if username:
        return f"user:{username}"
    key = request.session.get("viewer")
    if key and getattr(request.state, "returning_visitor", False):
        return f"visitor:{key}"
    return None


def count_view(request: Request, item_id: int) -> None:
    viewer = viewer_key(request) if _counting() else None
    if viewer:
        record_view(item_id, viewer)


def _counting() -> bool:
    # The static site's build renders every page through the app; those are not views or clicks
    from aidwatch.web.templating import templates
    return not templates.env.globals.get("static_export")


def count_click(request: Request, item_id: int) -> None:
    viewer = viewer_key(request) if _counting() else None
    if viewer:
        record_click(item_id, viewer)
