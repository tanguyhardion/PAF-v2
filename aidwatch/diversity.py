"""Keep one source from filling a selection (the daily digest, an overview)."""
from collections import defaultdict
from typing import Any, Dict, Iterable, List

# Every search result from a site that is not a configured source counts as this one source
DISCOVERED_SOURCE = "Discovered on the web"


def source_key(item: Dict[str, Any]) -> str:
    """The source an item counts against: its publisher, or one shared key for all discovered results."""
    return DISCOVERED_SOURCE if item.get("found_via") else (item.get("source_name") or "")


def cap_per_source(items: Iterable[Dict[str, Any]], limit: int, per_source: int) -> List[Dict[str, Any]]:
    """The first `limit` items, in the given order, with at most `per_source` from each source."""
    picked, counts = [], defaultdict(int)
    for item in items:
        key = source_key(item)
        if counts[key] < per_source:
            counts[key] += 1
            picked.append(item)
            if len(picked) >= limit:
                break
    return picked
