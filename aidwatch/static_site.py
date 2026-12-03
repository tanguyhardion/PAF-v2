"""
Read-only static copy of the app, for hosting without the Python backend (e.g. GitHub Pages).

The pages are rendered by the app itself, by default as an admin sees them, then saved as files:
  index.html                the Overview (latest published), overview/<id>/ for earlier ones
  feed/index.html           every signal; static/js/static-site.js filters them in the browser
  signal/<id>/index.html    each signal's own page (cards link there instead of opening the detail view)
  review/, prospects/, newsletters/, runs/, settings/   the admin pages (not with --visitor)
  static/                   CSS, JS and icons

Without the server nothing can be changed: static-site.js stops every action and says so. The data is a snapshot.

    python -m aidwatch.static_site --out _site                       # admin view, demo data (fictional): the default
    python -m aidwatch.static_site --out _site --visitor             # only what visitors see
    python -m aidwatch.static_site --out _site --db aidwatch.db       # a snapshot of a real database (a copy!)
    python -m aidwatch.static_site --out _site --demo                # the sample data of demo/demo.db (GitHub Pages)

--base is the path the site is served under ("/PAF-v2/" for a GitHub Pages project site), --site-url its full
address, used in the "Copy link" buttons.
"""

import argparse
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

TEST_ORIGIN = "http://static.export"

# Fictional signals, so the demo site needs no database. Dates are set relative to the build day
DEMO_SIGNALS = [
    # (days ago, source, title, summary, theme, industry, score, rationale, entities)
    (0, "Supervision Weekly", "Euro-area supervisor asks banks for an inventory of their AI models",
     "Banks are asked to list the AI models used in credit, fraud and customer service, with owners and validation "
     "status, ahead of next year's on-site reviews.", "Policy, Regulation & Society", "Financial Services", 91,
     "Directly about AI supervision of banks in our core markets.", ["AI Act"]),
    (0, "Insurance Tech Review", "Mid-size insurer cuts claims handling time with a generative AI assistant",
     "A Belgian mutual insurer reports a 30% shorter handling time on simple motor claims after six months, "
     "with adjusters reviewing every AI draft.", "Artificial Intelligence & ML", "Financial Services", 84,
     "A measured deployment in insurance, with numbers we can cite.", []),
    (0, "Cloud Ledger", "Sovereign cloud region opens in Luxembourg for regulated workloads",
     "A new cloud region targets banks and fund administrators that must keep data in the country, with "
     "managed data platforms and confidential computing.", "Enterprise Software & Cloud", "Financial Services", 78,
     "Data platform choices for Luxembourg financial clients.", []),
    (0, "Data Platform Journal", "Fund administrators move reporting to a lakehouse architecture",
     "Three administrators describe replacing nightly batch reporting with a shared lakehouse, and the data "
     "quality rules they had to agree on first.", "Developer Tools & Infrastructure", "Financial Services", 72,
     "Data platform modernisation in asset servicing.", []),
    (1, "Policy Brief", "Guidance on general-purpose AI obligations published for consultation",
     "The draft guidance explains documentation and transparency duties for providers of general-purpose AI "
     "models, with comments due in eight weeks.", "Policy, Regulation & Society", "Cross-Industry", 81,
     "Shapes what clients must ask of their AI vendors.", ["AI Act"]),
    (1, "Security Notes", "Prompt injection found in a customer service chatbot of a retail bank",
     "Researchers show how crafted messages made a bank's chatbot reveal internal instructions; the bank has "
     "since added input filtering and monitoring.", "Cybersecurity & Privacy", "Financial Services", 69,
     "AI risk and security, a frequent client question.", []),
    (2, "Public Sector Digital", "Ministry launches a framework contract for data and AI services",
     "A four-year framework covers data engineering, analytics and AI use cases for ministries and agencies, "
     "with lots for strategy and delivery.", "Market & Venture Capital", "Public Sector & Defense", 76,
     "A tender opportunity in the public sector.", []),
    (3, "Chip Watch", "New inference accelerators promise lower cost per token",
     "Vendors announce accelerators aimed at running language models more cheaply in data centres; independent "
     "benchmarks are not yet available.", "Hardware & Semiconductors", "Technology", 44,
     "Background on AI running costs, of indirect interest.", []),
    (4, "Fintech Daily", "Neobank raises funds to expand AI-driven credit scoring",
     "The bank plans to enter two new markets and to extend its scoring models to small businesses, subject "
     "to supervisory approval.", "Market & Venture Capital", "Financial Services", 58,
     "Market move in credit, with a regulatory angle.", []),
    (5, "Healthcare IT", "Hospital group pilots AI triage in emergency departments",
     "The pilot routes incoming patients with a model trained on past admissions; clinicians keep the final "
     "decision.", "Artificial Intelligence & ML", "Healthcare & Biotech", 35,
     "Outside our industries.", []),
]

DEMO_OVERVIEW = {
    "title": "Supervisors turn to AI inventories as insurers show measured gains",
    "overview": "Supervision of AI in banking moved from principles to concrete requests this week [1], while new "
                "guidance on general-purpose AI sets what clients must ask of their vendors [5]. On the delivery side, "
                "an insurer reported measured gains from a generative AI assistant [2].",
    "sections": [
        ("Regulation & Supervision", "Banks are asked to inventory their AI models before on-site reviews [1]. "
                                     "Draft guidance details transparency duties for general-purpose AI providers [5]."),
        ("Adoption", "A mid-size insurer cut claims handling time by 30% with adjusters reviewing AI drafts [2]. "
                     "Fund administrators are moving reporting to lakehouse platforms [4]."),
        ("Platforms & Risk", "A sovereign cloud region opens in Luxembourg for regulated workloads [3], and a chatbot "
                             "incident shows why input filtering matters [6]."),
    ],
}


def load_demo(db_path: str, admin: bool = False) -> None:
    """Fill an empty SQLite database with the demo signals and one published overview; with `admin`, also the
    data of the admin pages (static_demo.py)."""
    os.environ["DATABASE_PATH"] = db_path
    from aidwatch.citations import source_entry
    from aidwatch.static_demo import score_breakdown
    from aidwatch.db import get_item_by_id, init_db, insert_item, save_briefing

    init_db(db_path)
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    ids: List[int] = []
    for n, (ago, source, title, summary, theme, industry, score, why, entities) in enumerate(DEMO_SIGNALS):
        when = now - timedelta(days=ago, hours=n)
        item_id = insert_item({
            "canonical_url": f"https://example.com/demo/{n + 1}", "title": title, "source_name": source,
            "published_at": when.isoformat(), "ingested_date": when.strftime("%Y-%m-%d"), "summary": summary,
            "theme": theme, "industry": industry, "tier_score": 70.0, "relevance_score": float(score),
            "recency_score": 80.0, "total_score": float(score),
            "score_breakdown_json": score_breakdown(score),
            "raw_text": "", "created_at": when.isoformat(), "date_source": "feed", "found_at": when.isoformat(),
            "relevance_rationale": why, "entities": json.dumps(entities) if entities else None,
        }, db_path)
        ids.append(item_id)
    cited = [get_item_by_id(i) for i in ids[:6]]
    save_briefing({
        "period": "7d", "date_from": (now - timedelta(days=6)).strftime("%Y-%m-%d"),
        "date_to": now.strftime("%Y-%m-%d"), "title": DEMO_OVERVIEW["title"], "overview": DEMO_OVERVIEW["overview"],
        "body": "\n\n".join(f"## {h}\n\n{t}" for h, t in DEMO_OVERVIEW["sections"]),
        "sources_json": json.dumps([source_entry(it, section="") for it in cited]),
        "llm_model": "demo", "created_at": now.isoformat(timespec="seconds"), "status": "published",
    })
    if admin:
        from aidwatch.static_demo import load_admin_demo
        load_admin_demo(now, ids)


def page_file(path: str) -> str:
    """Where a page of the app is saved: "/" -> index.html (the toolbox home), "/feed" -> feed/index.html,
    "/overview?id=3" -> overview/3/index.html, "/signal/7" -> signal/7/index.html."""
    parts = urlsplit(path)
    query = parse_qs(parts.query)
    overview_id = query.get("id")
    if parts.path == "/overview" and overview_id:
        return f"overview/{overview_id[0]}/index.html"
    # Review tabs: "/review?status=rejected" -> review/rejected/index.html (the feed tab is the Review page itself)
    status = (query.get("status") or ["feed"])[0]
    if parts.path == "/review" and status != "feed":
        return f"review/{status}/index.html"
    clean = parts.path.strip("/")
    return f"{clean}/index.html" if clean else "index.html"


# Stands for a link to a page the static site does not have (an export, the login...); static-site.js says so
MISSING = "#static-missing"


def site_link(url: str, base: str, saved: Optional[set] = None) -> str:
    """An address inside the app, as it is on the static site under `base`. Others are left as they are.
    With `saved` (the files written), a link to a page that was not saved becomes MISSING."""
    if not url.startswith("/") or url.startswith("//"):
        return url
    parts = urlsplit(url)
    if parts.path.startswith("/static/"):
        return base + url[1:]
    target = page_file(url)
    if saved is not None and target not in saved:
        return MISSING
    if target.endswith("index.html"):
        target = target[: -len("index.html")]
    query = parts.query if parts.path == "/feed" else ""
    return base + target + (f"?{query}" if query else "")


_ATTR_LINK = re.compile(r'(\s(?:href|src|action|data-href)=")(/[^"]*)"')


def rewrite(html: str, base: str, site_url: str, saved: Optional[set] = None) -> str:
    """Point the page's links at the static files, and its own address at the real site."""
    html = html.replace(TEST_ORIGIN + "/", site_url)
    return _ATTR_LINK.sub(lambda m: f'{m.group(1)}{site_link(m.group(2), base, saved)}"', html)


def build(out: str, base: str = "/", site_url: str = "", db: Optional[str] = None,
          admin: bool = True, sample: bool = False) -> Dict[str, int]:
    """Render the pages into `out`, as an admin sees them unless `admin` is False. The data is `db`, else the
    sample data of demo/demo.db when `sample` is set, else the fictional data below. Returns how many of each
    were written."""
    base = "/" + base.strip("/") + "/" if base.strip("/") else "/"
    site_url = (site_url.rstrip("/") + "/") if site_url else base
    saved_env = {k: os.environ.get(k) for k in ("DATABASE_PATH", "DATABASE_URL", "REQUIRE_LOGIN",
                                                 "ADMIN_USERNAME", "ADMIN_PASSWORD")}
    work = tempfile.mkdtemp(prefix="aidwatch-site-")
    from aidwatch.web.routes import feed
    from aidwatch.web.templating import templates
    saved_globals = {k: templates.env.globals.get(k) for k in ("static_export", "static_note", "static_built")}
    saved_page_size = feed.PAGE_SIZE
    try:
        return _render(out, base, site_url, db, work, admin, sample)
    finally:
        # Leave the app as it was (this also runs inside the test suite)
        templates.env.globals.update(saved_globals)
        feed.PAGE_SIZE = saved_page_size
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
        shutil.rmtree(work, ignore_errors=True)


def _render(out: str, base: str, site_url: str, db: Optional[str], work: str, admin: bool,
            sample: bool = False) -> Dict[str, int]:
    demo = not db
    if db:
        os.environ["DATABASE_PATH"] = db
    elif sample:
        # A copy, so the build never changes the committed file
        from aidwatch import demo_db
        if not demo_db.available():
            raise RuntimeError(f"{demo_db.DEMO_DB_PATH} not found")
        db = os.path.join(work, "sample.db")
        shutil.copyfile(demo_db.DEMO_DB_PATH, db)
        os.environ["DATABASE_PATH"] = db
    else:
        db = os.path.join(work, "demo.db")
        load_demo(db, admin=admin)
    os.environ.pop("DATABASE_URL", None)   # always the given SQLite file, never a live database
    os.environ.pop("REQUIRE_LOGIN", None)

    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.db import get_briefings, get_items, get_newsletters, get_prospects, init_db
    from aidwatch.web.routes import feed
    from aidwatch.web.context import prospects_shown
    from aidwatch.web.templating import templates

    init_db(db)
    templates.env.globals["static_export"] = True
    templates.env.globals["static_built"] = datetime.now(timezone.utc).strftime("%d %b %Y")
    shown = prospects_shown()   # the Prospect Watch module (Settings, "Show in the toolbox")
    templates.env.globals["static_note"] = (
        ("Read-only preview with sample data: real articles from November 2026"
         + ("; the companies in Prospects are fictional, each modelled on a real event." if shown else ".") if sample
         else "Read-only snapshot. Log in to the app to review, run and write briefs." if not demo
         else "Read-only preview with fictional demo data.")
        + (" Shown as an admin sees it; nothing can be changed here." if admin else ""))
    feed.PAGE_SIZE = 100000   # every signal on one page; the browser filters them
    client = TestClient(main.app, base_url=TEST_ORIGIN)
    if admin:
        # Log in with throwaway credentials: the pages are then rendered as an admin sees them
        import secrets
        os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"] = "static-site", secrets.token_urlsafe(16)
        client.post("/login", data={"username": os.environ["ADMIN_USERNAME"],
                                    "password": os.environ["ADMIN_PASSWORD"]},
                    headers={"Origin": TEST_ORIGIN}, follow_redirects=False)
        if client.get("/review", follow_redirects=False).status_code != 200:
            raise RuntimeError("could not render the pages as an admin")

    pages = ["/", "/overview", "/feed?period=all"]
    briefings = get_briefings(limit=50)
    pages += [f"/overview?id={b['id']}" for b in briefings[1:]]   # the latest is /overview itself
    signals = get_items(limit=100000, hide_rejected=not admin)
    pages += [f"/signal/{i['id']}" for i in signals]
    if admin:
        pages += ["/review", "/review?status=rejected", "/newsletters", "/runs", "/settings"]
        if shown:
            pages += ["/prospects"] + [f"/prospects/company/{p['company_key']}" for p in get_prospects()]
        pages += [f"/newsletters/{n['id']}" for n in get_newsletters()]

    root = Path(out)
    if root.exists() and any(root.iterdir()):
        # Only ever replace an earlier build, never another folder given by mistake (e.g. "--out .")
        if not (root / ".nojekyll").exists():
            raise RuntimeError(f"{out} is not empty and is not an earlier build: choose another --out folder")
        shutil.rmtree(root)
    rendered = {}
    for path in pages:
        response = client.get(path, follow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(f"{path} answered {response.status_code}")
        rendered[page_file(path)] = response.text
    saved = set(rendered)
    for name, html in rendered.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rewrite(html, base, site_url, saved), encoding="utf-8")
    shutil.copytree("static", root / "static")
    (root / ".nojekyll").write_text("")   # serve the files as they are
    return {"pages": len(pages), "signals": len(signals), "overviews": len(briefings)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="_site", help="output folder (replaced)")
    parser.add_argument("--base", default="/", help='path the site is served under, e.g. "/PAF-v2/"')
    parser.add_argument("--site-url", default="", help="full address of the site, for the Copy link buttons")
    parser.add_argument("--db", default=None, help="SQLite database to publish (a copy); demo data if left out")
    parser.add_argument("--demo", action="store_true", help="publish the sample data of demo/demo.db")
    parser.add_argument("--visitor", action="store_true", help="only the visitor pages, as a visitor sees them")
    args = parser.parse_args()
    counts = build(args.out, args.base, args.site_url, args.db, admin=not args.visitor, sample=args.demo)
    print(f"Static site written to {args.out}: {counts['pages']} pages, {counts['signals']} signals, "
          f"{counts['overviews']} overviews.")


if __name__ == "__main__":
    main()
