"""The toolbox's tools (item 10 of the 27 Nov 2026 meeting). Each tool is a module with its own pages; the login,
the header and the look are shared. This one list renders the toolbox home (/), the header's tool switcher and
each tool's own nav (macros/nav.html)."""

from typing import Any, Dict, List, Optional

NEWS = "news"
PROSPECTS = "prospects"

MODULES: List[Dict[str, Any]] = [
    {
        "key": NEWS, "name": "News Watch", "icon": "newspaper", "href": "/feed", "admin": False,
        "blurb": "Sourced AI & data news, scored and summarised for eminence and proposals.",
        "pages": [
            {"key": "overview", "href": "/overview", "label": "Overview", "icon": "sparkles", "admin": False},
            {"key": "feed", "href": "/feed", "label": "Feed", "icon": "newspaper", "admin": False},
            {"key": "review", "href": "/review", "label": "Review", "icon": "list-checks", "admin": True},
            {"key": "newsletters", "href": "/newsletters", "label": "Newsletter", "icon": "mail", "admin": True},
            {"key": "runs", "href": "/runs", "label": "Runs", "icon": "history", "admin": True},
            {"key": "settings", "href": "/settings", "label": "Settings", "icon": "settings", "admin": True},
        ],
    },
    {
        # Shown only when Settings' "Show in the toolbox" is on (config.show_prospects), and to admins only
        "key": PROSPECTS, "name": "Prospect Watch", "icon": "telescope", "href": "/prospects", "admin": True,
        "blurb": "News about target clients, turned into project leads and tenders to answer.",
        "credit": "From an original idea by Mathis",
        "pages": [
            {"key": "prospects", "href": "/prospects", "label": "Companies", "icon": "building-2", "admin": True},
            # One Settings page for every tool; ?tool= keeps this tool's frame around it
            {"key": "settings", "href": "/settings?tool=prospects#prospect-watch", "label": "Settings",
             "icon": "settings", "admin": True},
        ],
    },
]


def visible_modules(admin: bool, prospects_shown: bool) -> List[Dict[str, Any]]:
    """The tools this person sees. Prospect Watch: admins only, and only while shown in Settings."""
    return [m for m in MODULES
            if (admin or not m["admin"]) and (m["key"] != PROSPECTS or prospects_shown)]


def current_module(active_page: Optional[str], tool: Optional[str],
                   modules: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The tool a page belongs to, None for the toolbox home and the login page. A page in several tools
    (Settings) takes the one named by `tool` (?tool= in the address), else the first."""
    owners = [m for m in modules if any(p["key"] == active_page for p in m["pages"])]
    return next((m for m in owners if m["key"] == tool), owners[0] if owners else None)


def module_pages(module: Optional[Dict[str, Any]], admin: bool) -> List[Dict[str, Any]]:
    """A tool's pages this person can open, for its nav."""
    return [p for p in (module or {}).get("pages", []) if admin or not p["admin"]]
