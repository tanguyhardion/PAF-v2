"""
Build demo/demo.db (Settings, "Demo database"; aidwatch/demo_db.py).

The data is real: published articles and company news, analysed as the app's AI would. It was made in two parts:
- a real News run into a fresh SQLite file (never the live database): DATABASE_URL emptied, DATABASE_PATH set to
  that file, then IngestionPipeline().run_pipeline(). Its AI provider was slow, so the run was stopped part way;
- more articles and the Prospect Watch companies, read on the web and analysed by Claude, given as a JSON file
  (--analysed). Its shape: {"news": [...], "prospects": [...]}; see load_news() and load_prospects() for fields.

Steps (each needs the previous one's output):

  .venv\\Scripts\\python.exe demo\\build_demo_db.py --source run.db --analysed analysed.json --overview-input overview_input.txt
      Writes demo/demo.building.db and, in overview_input.txt, the approved signals numbered per theme as the
      Overview would see them. Write the Overview from that (a JSON file: {"title", "overview",
      "sections": {"<theme>": {"heading", "text"}}}, citing signals as [n]), then:

  .venv\\Scripts\\python.exe demo\\build_demo_db.py --finish --overview overview.json
      Publishes that Overview, makes a newsletter draft from it, gives two companies a follow-up, drops the
      articles' full text, and moves the result to demo/demo.db. Without --overview, the Overview is written by
      the configured AI provider; --no-ai skips it.

Prospect Watch companies are anonymised: the build's real companies are replaced by the fictional ones of
demo/prospects.json, each modelled on a real event (names, other parties and figures changed, example.com links):

  .venv\Scripts\python.exe demo\build_demo_db.py --prospects demo\prospects.json

Curation: signals scoring 60+ are approved; low-relevance ones (under 35) are rejected with a reason; the rest
stay to review.
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "demo" / "demo.db"
WORK = ROOT / "demo" / "demo.building.db"
APPROVE_FROM = 60.0
REJECT_BELOW_RELEVANCE = 35.0
REJECT_REASONS_CYCLE = ("off_topic", "promotional", "weak_source")
DEMO_MODEL = "claude/demo"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", help="SQLite file a real run wrote to (its signals are kept)")
    parser.add_argument("--analysed", help="JSON file of analysed articles and companies")
    parser.add_argument("--overview-input", help="where to write the numbered signals the Overview is written from")
    parser.add_argument("--finish", action="store_true", help="second step: Overview, newsletter, follow-ups")
    parser.add_argument("--overview", help="JSON file with the Overview's text")
    parser.add_argument("--no-ai", action="store_true", help="with --finish and no --overview: skip the Overview")
    parser.add_argument("--prospects", help="replace demo/demo.db's Prospect Watch data with this JSON file")
    args = parser.parse_args()

    if args.prospects:
        shutil.copyfile(TARGET, WORK)
        _use(WORK)
        replace_prospects(json.loads(Path(args.prospects).read_text(encoding="utf-8"))["prospects"])
        shrink()
        WORK.replace(TARGET)
        print(f"Prospect Watch data replaced in {TARGET}")
        return

    if not args.finish:
        if not args.source:
            parser.error("--source is required for the first step")
        source = Path(args.source).resolve()
        if source in (TARGET.resolve(), WORK.resolve()):
            sys.exit("The source must be the run's own file, not a demo file.")
        shutil.copyfile(source, WORK)
    _use(WORK)

    if not args.finish:
        if args.analysed:
            data = json.loads(Path(args.analysed).read_text(encoding="utf-8"))
            load_news(data.get("news") or [])
            load_prospects(data.get("prospects") or [])
        finish_runs()
        review()
        if args.overview_input:
            Path(args.overview_input).write_text(overview_input(), encoding="utf-8")
            print(f"Overview input written to {args.overview_input}")
        return

    overview = None
    if args.overview:
        overview = write_overview(json.loads(Path(args.overview).read_text(encoding="utf-8")))
    elif not args.no_ai:
        overview = write_overview(None)
    newsletter(overview)
    followup()
    shrink()
    WORK.replace(TARGET)
    print(f"Demo database written to {TARGET}")


def _use(path: Path) -> None:
    """Point the app's database code at the demo file only, never the live database."""
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ["DATABASE_URL"] = ""
    os.environ["DATABASE_PATH"] = str(path)
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")   # the AI key, if any; DATABASE_URL and DATABASE_PATH stay as set above
    from aidwatch import db
    db.init_db(str(path))


def _parse_date(value: str) -> datetime:
    dt = datetime.fromisoformat(value.strip())
    if dt.tzinfo is None:
        # A date without a time: noon UTC, so the day shown is the same in European time zones
        dt = dt.replace(hour=12) if len(value.strip()) == 10 else dt
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_news(news: list) -> None:
    """Store analysed articles as the news pipeline would (same scoring, taxonomy and story grouping)."""
    from aidwatch import db, stories
    from aidwatch.config import load_config
    from aidwatch.llm.base import CONTENT_TYPES
    from aidwatch.parser import canonicalize_url
    from aidwatch.scorer import compute_item_score
    from aidwatch.ingest import fit_to_taxonomy
    config = load_config()
    now = datetime.now(timezone.utc)
    ids_by_url, stored = {}, 0
    for n in news:
        url = canonicalize_url(n["url"])
        if db.is_url_ingested(url):
            continue
        published = _parse_date(n["published_at"])
        scores = compute_item_score(tier_name=n.get("tier", "tier_2"), tier_weights_config=config.tiers,
                                    relevance_score=float(n["relevance"]), published_at_utc=published,
                                    weights_config=config.weights, max_age_hours=config.max_age_hours, now_utc=now)
        item = {
            "canonical_url": url, "title": n["title"], "source_name": n["publisher"],
            "published_at": published.isoformat(), "ingested_date": now.strftime("%Y-%m-%d"),
            "summary": n["summary"],
            "theme": fit_to_taxonomy(n["theme"], config.themes),
            "industry": fit_to_taxonomy(n["industry"], config.industries),
            "tier_score": scores["tier_score"], "relevance_score": scores["relevance_score"],
            "recency_score": scores["recency_score"], "total_score": scores["total_score"],
            "score_breakdown_json": scores["score_breakdown_json"], "raw_text": "",
            "created_at": datetime.now().isoformat(), "date_source": "article", "found_at": now.isoformat(),
            "found_via": None,
            "relevance_rationale": n.get("relevance_rationale"), "client_implication": n.get("client_implication"),
            "eminence_angle": n.get("eminence_angle"),
            "content_type": fit_to_taxonomy(n.get("content_type", ""), CONTENT_TYPES),
            "entities": json.dumps((n.get("entities") or [])[:8], ensure_ascii=False),
        }
        item_id = db.insert_item(item)
        if item_id:
            ids_by_url[n["url"]] = item_id
            stored += 1
    grouped = 0
    for n in news:
        other = n.get("same_story_as")
        if other and n["url"] in ids_by_url and other in ids_by_url:
            stories.merge(ids_by_url[n["url"]], ids_by_url[other])
            grouped += 1
    print(f"News: {stored} analysed articles stored, {grouped} grouped with the same story")


def load_prospects(companies: list) -> None:
    """Store companies' signals and proposals as Prospect Watch would."""
    from aidwatch import db
    from aidwatch.prospects import company_key
    now = datetime.now().isoformat()
    signals = proposals = 0
    for c in companies:
        key = company_key(c["company"])
        ids = []
        for s in c.get("signals") or []:
            published = _parse_date(s["published_at"]).isoformat() if s.get("published_at") else None
            signal_id = db.insert_signal({
                "company_key": key, "company": c["company"], "country": c.get("country"),
                "industry": c.get("industry"), "is_target": 0, "signal_type": s["signal_type"],
                "title": s["title"], "summary": s["summary"], "evidence": s.get("evidence", ""),
                "inferred_need": s.get("inferred_need", ""), "confidence": int(s.get("confidence") or 0),
                "source_url": s["source_url"], "source_name": s.get("source_name", ""),
                "fetch_mode": "notice" if s["signal_type"] == "tender" else "page",
                "published_at": published, "llm_model": DEMO_MODEL, "created_at": now,
                "date_source": "article", "deadline": s.get("deadline"),
            })
            if signal_id:
                ids.append(signal_id)
                signals += 1
        if c.get("followup"):
            f = c["followup"]
            db.set_company_followup(key, f.get("owner", "Demo owner"), f.get("stage", "New"),
                                    f.get("notes", "Sample follow-up for the demo."), bool(f.get("not_a_fit")))
        p = c.get("proposal")
        if p and ids:
            db.insert_proposal({
                "company_key": key, "company": c["company"], "country": c.get("country"),
                "industry": c.get("industry"), "title": p["title"], "need": p["need"], "project": p["project"],
                "why_now": p["why_now"], "scope": p["scope"], "contact_angle": p["contact_angle"],
                "matched_offer": p.get("matched_offer", "None"), "confidence": int(p.get("confidence") or 0),
                "signal_ids": json.dumps(ids), "status": "draft", "llm_model": DEMO_MODEL,
                "created_at": now, "updated_at": now,
            })
            proposals += 1
    print(f"Prospect Watch: {len(companies)} companies, {signals} signals, {proposals} proposals")


def replace_prospects(companies: list) -> None:
    """Drop every company, signal, proposal and follow-up, then load `companies` (load_prospects' format, plus an
    optional "followup": {"stage", "owner", "notes"})."""
    conn = sqlite3.connect(str(WORK))
    for table in ("prospect_signals", "proposals", "prospect_companies"):
        conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
    conn.commit()
    conn.close()
    load_prospects(companies)


def finish_runs() -> None:
    """The stopped run is marked as such; a Prospect Watch run records what was loaded."""
    conn = sqlite3.connect(str(WORK))
    conn.execute("UPDATE ingestion_runs SET status = 'INTERRUPTED', finished_at = COALESCE(finished_at, started_at) "
                 "WHERE status = 'RUNNING'")
    conn.commit()
    conn.close()


def review() -> None:
    from aidwatch import db
    conn = sqlite3.connect(str(WORK))
    rows = conn.execute("SELECT id, total_score, relevance_score FROM items WHERE review_status = 'pending' "
                        "ORDER BY total_score DESC").fetchall()
    conn.close()
    approved = rejected = 0
    for item_id, total, relevance in rows:
        if (total or 0) >= APPROVE_FROM:
            db.set_item_review(item_id, "approved")
            approved += 1
        elif (relevance or 0) < REJECT_BELOW_RELEVANCE:
            db.set_item_review(item_id, "rejected", REJECT_REASONS_CYCLE[rejected % len(REJECT_REASONS_CYCLE)])
            rejected += 1
    print(f"Signals: {approved} approved, {rejected} rejected, {len(rows) - approved - rejected} to review")


def overview_input() -> str:
    """The approved signals of the last 7 days, numbered per theme exactly as generate_briefing numbers them."""
    from aidwatch.briefing import _group_by_theme, _pick_signals, _signal_lines, resolve_window
    items = _pick_signals(resolve_window("7d")["filters"])
    out, n = [], 0
    for theme, group in _group_by_theme(items):
        numbered = [(n + k, it) for k, it in enumerate(group, start=1)]
        n += len(group)
        out.append(f"### THEME: {theme}\n{_signal_lines(numbered)}")
    return "\n\n".join(out)


class _ScriptedLLM:
    """Gives generate_briefing the Overview text written beforehand, instead of calling a model."""

    def __init__(self, text: dict):
        self.text = text

    def structured(self, prompt, schema, inputs):
        from aidwatch.briefing import HeadOutput, SectionOutput
        if schema is SectionOutput:
            section = (self.text.get("sections") or {}).get(inputs["theme"])
            return {**section, "llm_model": DEMO_MODEL} if section else None
        if schema is HeadOutput:
            return {"title": self.text.get("title", ""), "overview": self.text.get("overview", ""),
                    "llm_model": DEMO_MODEL}
        return None


def write_overview(text):
    from aidwatch.briefing import generate_briefing, publish_briefing
    briefing = generate_briefing("7d", llm=_ScriptedLLM(text) if text else None)
    if not briefing:
        print("Overview: nothing written (no approved signal, or no text)")
        return None
    publish_briefing(briefing["id"])
    print(f"Overview {briefing['id']} published: {briefing['title']}")
    return briefing


def newsletter(overview) -> None:
    from aidwatch import db
    from aidwatch.newsletter import overview_intro, snapshot_item
    from aidwatch.stories import one_per_story
    today = datetime.now()
    date_from, date_to = (today - timedelta(days=6)).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
    items = [snapshot_item(i) for i in one_per_story(db.get_approved_items(date_from, date_to))]
    if not items:
        print("Newsletter: no approved signal, none made")
        return
    title = "AI & Data Watch · this week"
    issue_id = db.create_newsletter(title, date_from, date_to, json.dumps(items))
    db.update_newsletter(issue_id, title, overview_intro(overview) if overview else "", json.dumps(items))
    print(f"Newsletter draft {issue_id} with {len(items)} signals")


def followup() -> None:
    from aidwatch import db
    prospects = sorted(db.get_prospects(), key=lambda p: -(p.get("signal_count") or 0))
    for prospect, stage in zip(prospects[:2], ("Qualified", "Contacted")):
        db.set_company_followup(prospect["company_key"], "Demo owner", stage, "Sample follow-up for the demo.", False)
        print(f"Follow-up: {prospect.get('company') or prospect['company_key']} → {stage}")


def shrink() -> None:
    conn = sqlite3.connect(str(WORK))
    conn.execute("UPDATE items SET raw_text = ''")
    conn.commit()
    conn.execute("VACUUM")
    conn.close()


if __name__ == "__main__":
    main()
