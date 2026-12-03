"""
"Next step" flags (item 5 of the 27 Nov 2026 meeting): what a reader would do with a signal, shared with the team.

- **Flags:** NEXT_STEPS gives the keys, icons and words every template shows. A logged-in user (or the admin) turns
  each flag on or off for themself; one signal can carry several flags from several people.
- **Shared:** everyone sees who flagged what (the detail view lists the names; cards show the counts), so the
  person who wants to write about a topic and the one who has information on it can find each other.
- **Feed:** the Next step filter keeps flagged signals (`step` in the address), and each flag moves a signal up
  the Recommended order a little (ranking.py).
"""

from typing import Any, Dict, List, Optional

from aidwatch.db import get_flags

# key stored, icon (lucide), the words on the button, what it means (tooltip)
NEXT_STEPS = [
    {"key": "write", "icon": "pen-line", "label": "I'd write about it",
     "hint": "Interested in writing an article or a post on this topic"},
    {"key": "dig", "icon": "telescope", "label": "Worth digging into",
     "hint": "A topic to look into further"},
    {"key": "info", "icon": "message-square-plus", "label": "I have info",
     "hint": "I know something about this: ask me"},
]
STEP_KEYS = tuple(s["key"] for s in NEXT_STEPS)
ANY_STEP = "any"
# The feed's Next step filter: value -> label
STEP_FILTERS = {"all": "All", ANY_STEP: "Any flag", **{s["key"]: s["label"] for s in NEXT_STEPS}}


def steps_for(value: Optional[str]) -> Optional[List[str]]:
    """The flags a feed filter keeps: None for all signals, every flag for "any", else that one flag."""
    if value == ANY_STEP:
        return list(STEP_KEYS)
    return [value] if value in STEP_KEYS else None


def attach_steps(items: List[Dict[str, Any]], username: Optional[str] = None) -> List[Dict[str, Any]]:
    """Add `steps` ({flag: [user names]}, only flags someone set) to each signal, and `my_steps` (the flags this
    user set) when a user is given."""
    flags = get_flags([int(i["id"]) for i in items])
    for item in items:
        item["steps"] = {k: v for k, v in flags.get(int(item["id"]), {}).items() if k in STEP_KEYS}
        if username:
            item["my_steps"] = [k for k, names in item["steps"].items() if username in names]
    return items


def step_keys(steps: Optional[Dict[str, List[str]]]) -> str:
    """"write|info": the flags a card carries, for the static site's Next step filter."""
    return "|".join(k for k in STEP_KEYS if (steps or {}).get(k))
