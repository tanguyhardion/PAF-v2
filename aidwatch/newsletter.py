"""Newsletter issues: composed by an admin from approved signals, then exported as Markdown or HTML.

An issue stores a snapshot of each signal (title, summary, link, tags), so a later edit to the
signal or to the issue's wording never changes what an issue said. Nothing is sent from here.
"""
import json
from typing import Any, Dict, List

ISSUE_STATUSES = ("draft", "final")


def snapshot_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """The fields of a signal that an issue keeps."""
    return {
        "item_id": item["id"],
        "title": item["title"],
        "summary": item["summary"],
        "url": item["canonical_url"],
        "source": item["source_name"],
        "theme": item["theme"],
        "industry": item["industry"],
        "score": round(item["total_score"]),
    }


def issue_items(issue: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        items = json.loads(issue.get("items_json") or "[]")
    except ValueError:
        return []
    return items if isinstance(items, list) else []


def render_markdown(issue: Dict[str, Any]) -> str:
    lines = [f"# {issue['title']}", ""]
    if issue.get("intro", "").strip():
        lines += [issue["intro"].strip(), ""]
    for n, item in enumerate(issue_items(issue), start=1):
        lines += [
            f"## {n}. [{item['title']}]({item['url']})",
            f"*{item['source']} · {item['theme']} · {item['industry']}*",
            "",
            item["summary"],
            "",
        ]
    lines.append(f"_Signals from {issue['date_from']} to {issue['date_to']}, reviewed before publication._")
    return "\n".join(lines) + "\n"
