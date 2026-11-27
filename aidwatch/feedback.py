"""
Reader feedback on signals: likes, dislikes and views.

- **Votes:** a logged-in user (or the admin) likes or dislikes a signal, one vote each; voting the same way again
  takes the vote back. Visitors are asked to log in.
- **Views:** a signal's detail view or page counts one view per viewer: the user name when logged in, otherwise
  a random key kept in the visitor's session. The static site's build counts nothing.
- **Score:** `net` (likes minus dislikes) orders the feed's "Most liked" sort; `approval` is the share of
  likes among votes, shown once a signal has any. Review shows both, to help decide what to approve.
"""

import secrets
from typing import Any, Dict, List, Optional

from fastapi import Request

from aidwatch.auth import current_username
from aidwatch.db import get_feedback_counts, get_vote, record_view

VOTES = {"up": 1, "down": -1, "clear": 0}
EMPTY = {"likes": 0, "dislikes": 0, "views": 0}


def summarise(counts: Dict[str, int]) -> Dict[str, Any]:
    """Counts plus the derived net and approval (None while nobody has voted)."""
    c = {**EMPTY, **counts}
    votes = c["likes"] + c["dislikes"]
    return {**c, "net": c["likes"] - c["dislikes"], "approval": round(100 * c["likes"] / votes) if votes else None}


def attach_feedback(items: List[Dict[str, Any]], username: Optional[str] = None) -> List[Dict[str, Any]]:
    """Add `feedback` to each signal, and `my_vote` (1, -1 or 0) when a user is given."""
    counts = get_feedback_counts([int(i["id"]) for i in items])
    for item in items:
        item["feedback"] = summarise(counts.get(int(item["id"]), {}))
        if username:
            item["my_vote"] = get_vote(int(item["id"]), username)
    return items


def viewer_key(request: Request) -> str:
    """Who is viewing: "user:<name>" when logged in, else a random key kept in the session."""
    username = current_username(request)
    if username:
        return f"user:{username}"
    key = request.session.get("viewer")
    if not key:
        key = request.session["viewer"] = secrets.token_urlsafe(12)
    return f"visitor:{key}"


def count_view(request: Request, item_id: int) -> None:
    # The static site's build renders every page through the app; those are not views
    from aidwatch.web.templating import templates
    if templates.env.globals.get("static_export"):
        return
    record_view(item_id, viewer_key(request))
