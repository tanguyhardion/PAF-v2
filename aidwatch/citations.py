"""
Numbered citations, shared by the overview (briefing.py) and topic briefs (topic_brief.py).

The model is given numbered signals and writes [n] after each fact. These helpers keep only numbers it was given,
and turn them into links to the cited articles when the text is shown.
"""

import html
import re
from typing import Any, Dict, Iterable, List

from aidwatch.security import is_web_url

CITE_RE = re.compile(r"\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]")
_SPLIT = re.compile(r"\s*[,;]\s*")


def numbers_in(text: str) -> List[int]:
    """Every number cited in the text, in order: "a [1] b [2, 3]" -> [1, 2, 3]."""
    return [int(n) for m in CITE_RE.finditer(text or "") for n in _SPLIT.split(m.group(1))]


def keep_citations(text: str, allowed: Iterable[int]) -> str:
    """The text on one line, with citations of numbers outside `allowed` removed."""
    allowed = set(allowed)

    def keep(match: "re.Match") -> str:
        return "".join(f"[{x}]" for x in _SPLIT.split(match.group(1)) if int(x) in allowed)

    return CITE_RE.sub(keep, " ".join((text or "").split()))


def link_citations(rendered: str, sources: List[Dict[str, Any]]) -> str:
    """Turn [n] / [n, m] in rendered HTML into links to the cited articles (sources[n - 1]). Unknown numbers and
    sources without a web address are dropped."""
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
        return "".join(one(int(x)) for x in _SPLIT.split(match.group(1)))

    return CITE_RE.sub(repl, rendered)


def source_entry(item: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
    """What a stored overview or brief keeps about one cited signal (it outlives later edits of the signal)."""
    return {
        "id": item["id"], "title": item["title"], "url": item["canonical_url"], "source": item["source_name"],
        "published_at": item.get("published_at"), "theme": item.get("theme"),
        "date_source": item.get("date_source"), "found_at": item.get("found_at"), **extra,
    }
