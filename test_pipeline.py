import os
import sqlite3
import time
from datetime import datetime, timezone, timedelta

def run_tests():
    print("=== AI & Data Watch Test Suite ===")
    # Never a live database: aidwatch.main loads .env, which may hold DATABASE_URL, and the tests that set up their
    # database after that would connect to it. load_dotenv keeps a value already set, even an empty one.
    os.environ["DATABASE_URL"] = ""

    # 1. Config Test
    from aidwatch.config import load_config
    cfg = load_config("config.yaml")
    assert len(cfg.themes) > 0, "Themes list should not be empty"
    assert len(cfg.industries) > 0, "Industries list should not be empty"
    assert len(cfg.sources.rss) > 0, "RSS sources should be populated"
    print("✔ Config loaded successfully.")

    # The page tests run with every module shown, from a copy of config.yaml (the real file is never written)
    show_modules_in_test_config()
    test_config_cache()

    # 2. Canonical URL & Date Parser Test
    from aidwatch.parser import canonicalize_url, is_older_than
    test_url = "https://example.com/article?utm_source=twitter&utm_medium=social&id=123#comments"
    clean_url = canonicalize_url(test_url)
    assert "utm_source" not in clean_url
    assert "id=123" in clean_url
    assert "#comments" not in clean_url
    print("✔ Canonicalization logic verified.")

    now = datetime.now(timezone.utc)
    old_date = now - timedelta(hours=50)
    recent_date = now - timedelta(hours=5)
    assert is_older_than(old_date, 48, now) is True
    assert is_older_than(recent_date, 48, now) is False
    assert is_older_than(recent_date, 2, now) is True
    print("✔ Max-age recency filter verified.")

    # 3. Database & FTS5 Test
    test_db = "test_aidwatch.db"
    if os.path.exists(test_db):
        os.remove(test_db)

    from aidwatch.db import init_db, insert_item, get_items, is_url_ingested
    init_db(test_db)

    dummy_item = {
        "canonical_url": "https://example.com/ai-agent-v1",
        "title": "Autonomous Agent Breakthrough in Reasoning",
        "source_name": "Ars Technica",
        "published_at": now.isoformat(),
        "ingested_date": now.strftime("%Y-%m-%d"),
        "summary": "Researchers announced an autonomous agent architecture achieving high benchmark scores.",
        "theme": "Artificial Intelligence & ML",
        "industry": "Technology",
        "tier_score": 100.0,
        "relevance_score": 90.0,
        "recency_score": 95.0,
        "total_score": 94.0,
        "score_breakdown_json": '{"tier": {"contribution": 30.0}, "relevance": {"contribution": 45.0}, "recency": {"contribution": 19.0}}',
        "raw_text": "Sample text",
        "created_at": now.isoformat()
    }

    item_id = insert_item(dummy_item, test_db)
    assert item_id is not None
    assert is_url_ingested(dummy_item["canonical_url"], test_db) is True

    # Test FTS Query
    results = get_items(query="breakthrough", db_path=test_db)
    assert len(results) == 1
    assert results[0]["id"] == item_id
    print("✔ SQLite FTS5 full-text search verified.")

    # 4. Scorer Test
    from aidwatch.scorer import compute_item_score
    scores = compute_item_score(
        tier_name="tier_1",
        tier_weights_config=cfg.tiers,
        relevance_score=85,
        published_at_utc=now,
        weights_config=cfg.weights,
        now_utc=now
    )
    assert 0 <= scores["total_score"] <= 100
    assert "score_breakdown_json" in scores
    print(f"✔ Scorer verified. Total score: {scores['total_score']}/100")

    # 5. Review workflow
    test_review(dummy_item, item_id, test_db)

    # 6. Prospect Watch (offline: fake search, fetcher and LLM)
    test_prospects(cfg, test_db)

    # 7. Overview article (offline: fake LLM)
    test_briefing(cfg)

    # 8. Publication dates and search sources (offline: fake feeds, search, pages and LLM)
    test_dates_and_sources(cfg, test_db)

    # 9. Usefulness for proposals: richer analysis, permalinks, shareable filters, paging, topic briefs
    test_proposal_usefulness(cfg, test_db)

    # 10. Prospects: one open draft per company, follow-up, CSV, citations, languages, exclusions, tenders
    test_prospect_followup(cfg, test_db)
    test_settings_cleanup()
    test_navigation()
    test_toolbox()
    test_run_choices()
    test_daily_schedule()
    test_demo_database()
    test_setup_check()
    test_session_secret()

    # 11. Stories: the same news from several sources grouped, shown and counted once
    test_stories(cfg, test_db)

    # 11b. Likes, dislikes and views; the user login
    test_feedback(dummy_item)

    # 11b2. The feed's Recommended order: score fading with age, votes, clicks through and views
    test_recommended(dummy_item)

    # 11b3. Next-step flags shared with the team (write about it, dig deeper, I have info)
    test_next_steps(dummy_item)

    # 11c. Newsletter: top picks by interest, a few added by hand, links back to the app; sent once
    test_newsletter_picks(dummy_item)
    test_newsletter_send_once()

    # 11d. Where a signal happens: a country, a region or Global; the feed's Place filter
    test_geography(dummy_item)

    # 12. Deployment hardening
    test_security(dummy_item)
    test_no_inline_script()

    # 12. Static copy of the visitor pages (GitHub Pages), last: it switches the app to its own database
    test_static_site()

    # 13. Prospect Watch hidden (the default): no page, menu entry, Run now choice or static page
    test_hidden_prospects()

    # Clean up test db
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(test_db + suffix):
            os.remove(test_db + suffix)

    print("\nAll component tests passed successfully!")

def set_test_config(**values):
    """Write values into the test copy of config.yaml (CONFIG_PATH)."""
    import yaml
    path = os.environ["CONFIG_PATH"]
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    data.update(values)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def show_modules_in_test_config():
    import shutil
    import tempfile
    path = os.path.join(tempfile.mkdtemp(), "config.yaml")
    shutil.copy("config.yaml", path)
    os.environ["CONFIG_PATH"] = path
    set_test_config(show_prospects=True)


def test_hidden_prospects():
    """Prospect Watch hidden in Settings: its pages answer 404 and nothing in the app or the static site leads to
    them; its settings stay in the Settings form, so saving the page keeps them."""
    import re
    import tempfile
    from pathlib import Path
    from fastapi.testclient import TestClient
    from aidwatch import main, static_site
    from aidwatch.config import AppConfig, load_config
    from aidwatch.web.routes.settings import config_from_form

    from aidwatch.db import init_db
    init_db("test_aidwatch.db")   # the static site test before this one left the app on its own database
    assert AppConfig().show_prospects is False, "hidden unless switched on"
    set_test_config(show_prospects=False)
    saved_env = {k: os.environ.get(k) for k in ("ADMIN_USERNAME", "ADMIN_PASSWORD")}
    os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"] = "admin", "a-much-longer-passphrase"
    try:
        client = TestClient(main.app, base_url="http://testserver")
        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"},
                    headers={"origin": "http://testserver"})
        page = client.get("/runs").text
        assert 'href="/prospects"' not in page and "/review" in page, "no menu entry"
        assert "Prospect Watch only" not in page and 'value="news"' in page and 'value="both"' not in page
        for path in ("/prospects", "/prospects.csv", "/prospects/company/acme"):
            assert client.get(path, follow_redirects=False).status_code == 404, path
        assert client.post("/prospects/run", headers={"origin": "http://testserver"}).status_code == 404
        settings = client.get("/settings").text
        assert re.search(r'name="show_prospects" value="1"\s*>', settings), "the switch is off"
        assert "Hidden from everyone, admins included" in settings and 'name="prospects_countries"' in settings, "settings kept"
        assert "Show in the toolbox" in settings and 'id="prospect-watch"' in settings
        # Hidden from admins too: no tile on the toolbox home, no entry in the tool switcher
        home = client.get("/").text
        assert "Prospect Watch" not in home and 'href="/prospects"' not in home and "News Watch" in home
        tool_menu = page[page.index('id="tool-menu"'):]
        assert "Prospect Watch" not in tool_menu[:tool_menu.index("</div>\n")]
        # Saving Settings with the box ticked shows the module again
        from starlette.datastructures import FormData
        assert config_from_form(FormData([("show_prospects", "1")])).show_prospects
        assert not config_from_form(FormData([])).show_prospects

        # The static site saves no Prospects page and links to none
        out = Path(tempfile.mkdtemp()) / "site"
        static_site.build(str(out), "/PAF-v2/", "https://example.github.io/PAF-v2/")
        assert not (out / "prospects").exists()
        assert "/prospects" not in (out / "runs" / "index.html").read_text(encoding="utf-8")
        assert "companies in Prospects" not in (out / "index.html").read_text(encoding="utf-8")
    finally:
        set_test_config(show_prospects=True)
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Prospect Watch hidden verified (no page, menu entry, Run now choice or static page; settings kept).")


def test_review(dummy_item, item_id, test_db):
    from aidwatch.db import (
        get_items, get_item_by_id, get_review_counts, get_top_items_by_date,
        insert_item, set_item_review, set_item_tags,
    )
    today = dummy_item["ingested_date"]
    other_id = insert_item({**dummy_item, "canonical_url": "https://example.com/other", "title": "Cloud pricing update"}, test_db)

    # New signals wait in the queue
    assert get_item_by_id(item_id)["review_status"] == "pending"
    assert get_review_counts() == {"pending": 2, "approved": 0, "rejected": 0}

    set_item_review(item_id, "approved")
    set_item_review(other_id, "rejected")
    assert get_item_by_id(item_id)["reviewed_at"]
    assert get_review_counts() == {"pending": 0, "approved": 1, "rejected": 1}
    assert [i["id"] for i in get_items(review_status="rejected")] == [other_id]

    # Rejected signals leave the public feed and the digest
    assert [i["id"] for i in get_items(hide_rejected=True)] == [item_id]
    assert [i["id"] for i in get_top_items_by_date(today)] == [item_id]

    # Back to pending clears the review date
    set_item_review(other_id, "pending")
    assert get_item_by_id(other_id)["reviewed_at"] is None
    try:
        set_item_review(item_id, "maybe")
        raise AssertionError("Unknown status should be refused")
    except ValueError:
        pass

    # Manual tags replace the AI ones and stay searchable
    set_item_tags(item_id, "Data Platforms", "Healthcare")
    item = get_item_by_id(item_id)
    assert (item["theme"], item["industry"]) == ("Data Platforms", "Healthcare")
    assert [i["id"] for i in get_items(query="Healthcare")] == [item_id]
    assert get_items(theme="Data Platforms")[0]["id"] == item_id
    assert (item["ai_theme"], item["ai_industry"]) == (dummy_item["theme"], dummy_item["industry"])
    set_item_tags(item_id, "Cloud", "Healthcare")
    assert get_item_by_id(item_id)["ai_theme"] == dummy_item["theme"], "The AI's first tags are kept"
    print("✔ Review workflow verified (approve, reject, undo, manual tags).")

    # The bulk action takes every signal of the feed below a score out of it, and nothing else
    from aidwatch.db import bulk_reject_below
    low_id = insert_item({**dummy_item, "canonical_url": "https://example.com/low", "title": "Minor note", "total_score": 20.0}, test_db)
    assert bulk_reject_below(40) == [low_id]
    assert get_item_by_id(low_id)["review_status"] == "rejected"
    assert get_item_by_id(other_id)["review_status"] == "pending"
    assert bulk_reject_below(40) == []
    assert get_review_counts() == {"pending": 1, "approved": 1, "rejected": 1}

    # A rejection keeps its reason; an unknown one becomes "other", and any other status clears it
    set_item_review(other_id, "rejected", "duplicate")
    assert get_item_by_id(other_id)["reject_reason"] == "duplicate"
    set_item_review(other_id, "rejected", "made-up")
    assert get_item_by_id(other_id)["reject_reason"] == "other"
    set_item_review(other_id, "approved", "duplicate")
    assert get_item_by_id(other_id)["reject_reason"] is None
    assert get_item_by_id(low_id)["reject_reason"] == "low_score"   # set by the bulk action
    print("✔ Bulk review verified.")

    test_newsletter(item_id, other_id, today)


def test_newsletter(item_id, other_id, today):
    import json
    from aidwatch.db import (
        create_newsletter, delete_newsletter, get_feed_items, get_item_by_id,
        get_newsletter, get_newsletters, set_newsletter_status, update_newsletter,
    )
    from aidwatch.newsletter import issue_items, render_markdown, snapshot_item

    # Every signal in the feed, whether an admin looked at it or not (the rejected one is left out)
    approved = get_feed_items(today, today)
    assert {i["id"] for i in approved} == {item_id, other_id}
    assert get_feed_items("2000-01-01", "2000-01-02") == []

    issue_id = create_newsletter("Weekly watch", today, today, json.dumps([snapshot_item(i) for i in approved]))
    issue = get_newsletter(issue_id)
    assert issue["status"] == "draft" and len(issue_items(issue)) == 2

    # Edit: keep one signal, reword it, add an intro
    kept = {**snapshot_item(get_item_by_id(other_id)), "summary": "Edited summary."}
    update_newsletter(issue_id, "Weekly watch #1", "Hello team.", json.dumps([kept]))
    set_newsletter_status(issue_id, "final")
    issue = get_newsletter(issue_id)
    markdown = render_markdown(issue)
    assert issue["status"] == "final" and markdown.startswith("# Weekly watch #1")
    assert "Hello team." in markdown and "Edited summary." in markdown
    assert "(https://example.com/other)" in markdown and "Autonomous Agent" not in markdown

    # Exports group signals by theme, in the issue's order, numbered through the whole issue
    from aidwatch.newsletter import group_by_theme, overview_intro
    rows = [{"title": t, "theme": th} for t, th in (("a", "Cloud"), ("b", "AI"), ("c", "Cloud"))]
    assert [(th, [(n, i["title"]) for n, i in e]) for th, e in group_by_theme(rows)] == \
        [("Cloud", [(1, "a"), (2, "c")]), ("AI", [(3, "b")])]
    theme = get_item_by_id(other_id)["theme"]
    assert f"## {theme}\n\n### 1. [" in markdown
    # An introduction drafted from an overview drops its citation numbers
    assert overview_intro({"overview": "Banks adopt AI [1][2], and supervisors react [3]."}) == \
        "Banks adopt AI, and supervisors react."
    assert overview_intro(None) == ""
    # The signal itself is untouched by edits made in the issue
    assert get_item_by_id(other_id)["summary"] != "Edited summary."

    assert [i["id"] for i in get_newsletters()] == [issue_id]
    test_newsletter_email(issue)
    delete_newsletter(issue_id)
    assert get_newsletter(issue_id) is None
    print("✔ Newsletter issues verified (compose, edit, finalize, export, delete).")


def test_newsletter_email(issue):
    """Sending over SMTP, with the SMTP server replaced by a fake."""
    import smtplib
    from aidwatch import newsletter
    from aidwatch.db import get_newsletter, get_newsletter_sends, record_newsletter_send
    from aidwatch.newsletter import MailError, mail_configured, parse_recipients, send_issue

    assert parse_recipients("a@example.com, b@example.com\nA@example.com;") == ["a@example.com", "b@example.com"]
    try:
        parse_recipients("not-an-address")
        assert False, "An invalid address should be refused"
    except ValueError:
        pass

    saved = {k: os.environ.pop(k, None) for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM")}
    real_smtp = smtplib.SMTP
    sent, calls = [], []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            calls.append(("connect", host, port))
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def starttls(self):
            calls.append(("starttls",))
        def login(self, user, password):
            calls.append(("login", user))
        def send_message(self, msg):
            if msg["To"].startswith("bounce"):
                raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"No such user")})
            sent.append(msg)

    try:
        assert not mail_configured()
        try:
            send_issue(issue, "<p>html</p>", ["a@example.com"])
            assert False, "Sending without SMTP settings should fail"
        except MailError:
            pass

        os.environ.update(SMTP_HOST="smtp.example.com", SMTP_USER="watch", SMTP_PASSWORD="secret",
                          MAIL_FROM="AI & Data Watch <watch@example.com>")
        newsletter.smtplib.SMTP = FakeSMTP
        assert mail_configured()
        try:
            send_issue(issue, "<p>html</p>", [])
            assert False, "Sending without recipients should fail"
        except MailError:
            pass

        delivered, failed = send_issue(issue, "<p>html version</p>", ["a@example.com", "bounce@example.com", "b@example.com"])
        assert delivered == ["a@example.com", "b@example.com"] and list(failed) == ["bounce@example.com"]
        assert calls == [("connect", "smtp.example.com", 587), ("starttls",), ("login", "watch")]
        # One message per recipient, HTML with a plain-text fallback
        assert [m["To"] for m in sent] == delivered and "Bcc" not in sent[0]
        assert sent[0]["Subject"] == issue["title"] and "watch@example.com" in sent[0]["From"]
        assert "Edited summary." in sent[0].get_body(("plain",)).get_content()
        assert "html version" in sent[0].get_body(("html",)).get_content()

        send_issue(issue, "<p>html</p>", ["me@example.com"], subject_prefix="[Test] ")
        assert sent[-1]["Subject"] == "[Test] " + issue["title"]
    finally:
        newsletter.smtplib.SMTP = real_smtp
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value

    record_newsletter_send(issue["id"], "admin", delivered, list(failed))
    record = get_newsletter_sends(issue["id"])
    assert get_newsletter(issue["id"])["status"] == "sent"
    assert len(record) == 1 and record[0]["recipients"] == "a@example.com, b@example.com"
    assert record[0]["failed"] == "bounce@example.com" and record[0]["sent_by"] == "admin"
    print("✔ Newsletter email verified (recipients, SMTP send, partial failure, sent record).")


def test_prospects(cfg, test_db):
    import urllib.robotparser
    from aidwatch.config import parse_targets, format_targets, parse_offers, parse_countries
    from aidwatch.prospects import ProspectPipeline, PoliteFetcher, company_key, heat_score, USER_AGENT
    from aidwatch.db import get_prospects, get_signals, get_proposals, set_proposal_status, delete_company

    assert company_key("ACME Group SA") == company_key("Acme") == "acme"
    assert company_key("Société Générale SA") == "societe-generale" and company_key("Straße AG") == "strasse"
    targets = parse_targets("Acme | acme.com | Logistics | fr | https://acme.com/rss, https://acme.com/rss2")
    assert targets[0].country == "FR" and len(targets[0].rss) == 2
    assert parse_targets(format_targets(targets))[0] == targets[0]
    assert parse_offers("Data | platforms\nAI")[1].name == "AI"
    assert parse_countries("fr, be\nch") == ["FR", "BE", "CH"]

    now = datetime.now(timezone.utc)
    fresh = heat_score({"top_confidence": 80, "signal_count": 3, "last_signal_at": now.isoformat()}, now)
    stale = heat_score({"top_confidence": 80, "signal_count": 3, "last_signal_at": (now - timedelta(days=28)).isoformat()}, now)
    assert fresh > stale > 0
    print(f"✔ Prospect helpers verified (heat fresh {fresh}, 4 weeks old {stale}).")

    # Compliance checks
    assert PoliteFetcher.reserves_tdm('<meta name="tdm-reservation" content="1">')
    assert not PoliteFetcher.reserves_tdm('<meta name="description" content="1">')
    fetcher = PoliteFetcher()
    blocked = urllib.robotparser.RobotFileParser()
    blocked.parse(["User-agent: *", "Disallow: /news/"])
    fetcher._robots["https://blocked.example"] = blocked
    page = fetcher.fetch_text("https://blocked.example/news/a", "snippet text")
    assert page == {"text": "snippet text", "mode": "snippet:robots"}
    assert blocked.can_fetch(USER_AGENT, "https://blocked.example/about")
    print("✔ robots.txt and TDM opt-out respected.")

    # End-to-end with fakes
    class FakeLLM:
        def structured(self, prompt, schema, inputs):
            if schema.__name__ == "SignalOutput":
                relevant = "Acme" in inputs["raw_title"]
                return {"is_relevant": relevant, "company": "Acme SA" if relevant else "", "signal_type": "funding",
                        "title": inputs["raw_title"], "summary": "Acme raised funds to modernise its data stack.",
                        "evidence": "x" * 500, "inferred_need": "Data platform", "confidence": 80, "llm_model": "fake/m"}
            return {"title": "Data platform for Acme", "need": "Modern data stack", "project": "Build it",
                    "why_now": "Funding [1]", "scope": "3 months", "contact_angle": "Congratulate on funding",
                    "matched_offer": "Data platform", "confidence": 75, "llm_model": "fake/m"}

    class FakeFetcher:
        def fetch_text(self, url, snippet):
            return {"text": snippet, "mode": "snippet:tdm"}

    pcfg = cfg.model_copy(deep=True)
    pcfg.prospects.enabled = True
    pcfg.prospects.tenders.enabled = False   # tested offline in test_prospect_followup
    pcfg.prospects.targets = targets[:1]
    pcfg.prospects.targets[0].rss = []
    pcfg.prospects.countries, pcfg.prospects.industries = ["FR"], ["Logistics"]
    pipeline = ProspectPipeline(pcfg, db_path=test_db, llm=FakeLLM(), fetcher=FakeFetcher())
    queries = pipeline.build_queries()
    assert len(queries) == 2 and queries[0]["region"] == "fr-fr"
    pipeline.search_news = lambda query, region: [
        {"url": "https://news.example/acme-funding?utm_source=x", "title": "Acme raises EUR 20m", "snippet": "Acme...",
         "source_name": "News", "published_at": now},
        {"url": "https://news.example/market", "title": "Logistics market overview", "snippet": "...",
         "source_name": "News", "published_at": now},
        {"url": "https://news.example/old", "title": "Acme old news", "snippet": "...",
         "source_name": "News", "published_at": now - timedelta(days=60)},
    ]
    result = pipeline.run_pipeline(triggered_by="test")
    assert result["status"] == "SUCCESS", result
    assert result["items_ingested"] == 1 and result["proposals"] == 1, result
    signal = get_signals(company_key="acme")[0]
    assert signal["company"] == "Acme" and signal["is_target"] == 1 and signal["fetch_mode"] == "snippet:tdm"
    assert len(signal["evidence"]) <= 300 and "utm_source" not in signal["source_url"]
    assert get_prospects(country="FR")[0]["draft_count"] == 1
    proposal = get_proposals(status="draft")[0]
    set_proposal_status(proposal["id"], "approved")
    assert get_proposals(status="approved")[0]["id"] == proposal["id"]

    # A second run finds nothing new
    assert pipeline.run_pipeline(triggered_by="test")["items_ingested"] == 0
    delete_company("acme")
    assert not get_signals(company_key="acme") and not get_proposals(company_key="acme")
    print("✔ Prospect Watch pipeline verified (signals, proposals, review, erasure).")


def test_outbound_fetching():
    """Links from feeds stay on the public internet, downloads have a time limit, and a production
    server never switches to another database on its own."""
    import http.server
    import socket
    import threading
    from aidwatch import db, net
    from aidwatch.parser import extract_article_text

    for internal in ("http://127.0.0.1:8000/admin", "http://localhost/", "http://10.1.2.3/", "http://169.254.169.254/latest",
                     "http://[::1]/", "http://192.168.1.10/wiki", "file:///etc/passwd", "ftp://example.com/x", ""):
        assert not net.is_public_url(internal), internal
    assert net.is_public_url("https://8.8.8.8/") and net.is_public_url("http://[2001:4860:4860::8888]/")

    article = b"<html><body><article><h1>Internal plan</h1><p>" + b"Confidential roadmap of the company. " * 20 + b"</p></article></body></html>"

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/page")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(article)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stalled = socket.socket()          # accepts connections and never answers
    stalled.bind(("127.0.0.1", 0))
    stalled.listen(1)
    local = f"http://127.0.0.1:{server.server_port}"
    saved = {k: os.environ.get(k) for k in ("ALLOW_INTERNAL_URLS", "APP_ENV", "DATABASE_URL")}
    real_check = net.is_public_url
    try:
        os.environ.pop("ALLOW_INTERNAL_URLS", None)
        # A source chosen by an admin may be anywhere; a link found in a feed may not be internal
        assert "Confidential" in net.fetch_text(f"{local}/page", "test")
        assert extract_article_text(f"{local}/page", "the snippet") == "the snippet"
        # A public page that redirects to an internal one is refused at the redirect
        net.is_public_url = lambda url: "/redirect" in url
        assert extract_article_text(f"{local}/redirect", "the snippet") == "the snippet"
        net.is_public_url = real_check
        os.environ["ALLOW_INTERNAL_URLS"] = "1"
        assert "Confidential" in extract_article_text(f"{local}/page", "the snippet")
        os.environ.pop("ALLOW_INTERNAL_URLS")

        # A source that never answers ends in an error instead of blocking the run for ever
        started = time.monotonic()
        try:
            net.fetch_feed(f"http://127.0.0.1:{stalled.getsockname()[1]}/feed", "test", timeout=1)
            raise AssertionError("a stalled feed should time out")
        except OSError:
            pass
        assert time.monotonic() - started < 10

        # Production: PostgreSQL being down is an error, and the app keeps the database it was using
        current = db._backend
        os.environ.update(APP_ENV="production", DATABASE_URL="postgresql://u:p@127.0.0.1:1/none?connect_timeout=2")
        try:
            db.init_db()
            raise AssertionError("a production server must not switch to SQLite on its own")
        except AssertionError:
            raise
        except Exception:
            pass
        assert db._backend is current
    finally:
        net.is_public_url = real_check
        server.shutdown()
        stalled.close()
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Outbound fetching verified (internal links refused, time limit on feeds, no silent database switch).")


def test_briefing(cfg):
    from aidwatch.briefing import generate_briefing, render_briefing, _link_citations
    from aidwatch.db import get_latest_briefing

    sources = [
        {"title": 'A "quoted" <title>', "source": "Src", "url": "https://example.com/a?x=1&y=2"},
        {"title": "Bad", "source": "Src", "url": "javascript:alert(1)"},
    ]
    linked = _link_citations("<p>Fact [1]. Bad link [2]. Unknown [9]. Pair [1, 2].</p>", sources)
    assert linked.count('class="cite"') == 2, linked
    assert 'href="https://example.com/a?x=1&amp;y=2"' in linked
    assert "javascript:" not in linked and "[9]" not in linked and "<title>" not in linked

    from aidwatch.briefing import SectionOutput, _cited

    # Citations outside a section's own signals are dropped; its signals the model did not cite are appended
    assert _cited("Fact [2]. Wrong [9]. Pair [2, 9].", [2, 3]) == "Fact [2]. Wrong . Pair [2]. [3]"

    class FakeLLM:
        def __init__(self, section, head=None):
            self.section, self.head, self.seen = section, head, []

        def structured(self, prompt, schema, inputs):
            self.seen.append(inputs)
            return self.section if schema is SectionOutput else self.head

    fake = FakeLLM(
        {"heading": "## Agents", "text": "An agent shipped [1]. <script>x</script>", "llm_model": "fake/model"},
        {"title": "Agents everywhere", "overview": "Agents moved fast.", "llm_model": "fake/model"},
    )
    saved = generate_briefing("7d", config=cfg, llm=fake)
    assert saved and saved["id"] and "[1]" in fake.seen[0]["signals"]
    assert saved["title"] == "Agents everywhere" and saved["llm_model"] == "fake/model"
    assert saved["body"].startswith("## Agents\n\nAn agent shipped [1].") and "###" not in saved["body"]
    # Written from the feed's signals (never a rejected one), and saved as a draft that visitors do not see
    from aidwatch.briefing import publish_briefing, withdraw_briefings_citing
    from aidwatch.db import get_item_by_id
    stored = get_latest_briefing(published_only=False)
    assert stored["id"] == saved["id"] and stored["status"] == "draft"
    assert stored["title"] == "Agents everywhere" and stored["period"] == "7d"
    assert (get_latest_briefing() or {}).get("id") != saved["id"]
    shown = render_briefing(stored)
    assert shown["sources"] and shown["sources"][0]["cited"]
    assert all(get_item_by_id(src["id"])["review_status"] != "rejected" for src in shown["sources"])
    assert 'class="cite"' in shown["body_html"] and "<script>" not in shown["body_html"]
    publish_briefing(saved["id"])
    assert get_latest_briefing()["id"] == saved["id"]

    # Every model failing stores nothing
    before = get_latest_briefing(published_only=False)["id"]
    assert generate_briefing("7d", config=cfg, llm=FakeLLM(None, None)) is None
    assert get_latest_briefing(published_only=False)["id"] == before

    # A cited signal that is rejected takes the overview down, and it cannot be published again
    from aidwatch.db import set_briefing_status, set_item_review
    cited = shown["sources"][0]["id"]
    assert withdraw_briefings_citing(cited) == 1
    assert (get_latest_briefing() or {}).get("id") != saved["id"]
    assert get_latest_briefing(published_only=False)["status"] == "withdrawn"
    assert publish_briefing(saved["id"]) is False
    # A draft citing a rejected signal cannot be published either
    set_briefing_status(saved["id"], "draft")
    set_item_review(cited, "rejected")
    assert publish_briefing(saved["id"]) is False
    set_item_review(cited, "approved")
    assert publish_briefing(saved["id"]) is True   # restored for the web tests below
    print("✔ Overview verified (citations linked and escaped, stored, model failure handled).")


def test_geography(dummy_item):
    """The analysis tags each signal with a country, a region or Global; the feed filters by place, a region
    keeping its countries; older signals (no tag) show nothing."""
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.db import get_geographies, get_item_by_id, get_item_stats, get_items, insert_item
    from aidwatch.geography import fit_geography, place_keys, place_options, places_for
    from aidwatch.llm.base import ItemAnalysisOutput, normalize

    # The model's answer mapped onto known places: a country, a region, else Global
    assert fit_geography(" luxembourg ") == "Luxembourg" and fit_geography("USA") == "United States"
    assert fit_geography("European Union") == "Europe" and fit_geography("APAC") == "Asia-Pacific"
    assert fit_geography("Atlantis") == fit_geography("") == fit_geography(None) == "Global"
    analysed = normalize(ItemAnalysisOutput(title="t", summary="s", theme="x", industry="y", relevance_score=50,
                                            relevance_rationale="r", geography="Grand Duchy? no: Luxembourg"))
    assert analysed["geography"] == "Global", "an unclear answer is not guessed"
    assert normalize(ItemAnalysisOutput(title="t", summary="s", theme="x", industry="y", relevance_score=50,
                                        relevance_rationale="r", geography="France"))["geography"] == "France"
    assert normalize(ItemAnalysisOutput(title="t", summary="s", theme="x", industry="y", relevance_score=50,
                                        relevance_rationale="r"))["geography"] == "Global", "a small model's omission"
    assert "Luxembourg" in places_for("Europe") and "Europe" in places_for("Europe")
    assert places_for("Luxembourg") == ["Luxembourg"] and places_for("all") is None
    assert place_keys("Luxembourg") == "luxembourg|europe" and place_keys("Global") == "global" and place_keys(None) == ""
    labels = [v for v, _ in place_options(["Luxembourg", "Europe", "Global", "France"])]
    assert labels[:2] == ["all", "Europe"] and labels[-3:] == ["France", "Luxembourg", "Global"]

    day = "2001-04-02"
    ids = {}
    for place in ("Luxembourg", "Europe", "United States", "Global", None):
        ids[place] = insert_item({**dummy_item, "canonical_url": f"https://geo.example/{place}", "title": f"Geo {place}",
                                  "ingested_date": day, "geography": place})
    assert get_item_by_id(ids["Luxembourg"])["geography"] == "Luxembourg"
    assert get_item_by_id(ids[None])["geography"] is None
    in_europe = {i["id"] for i in get_items(date=day, places=places_for("Europe"))}
    assert in_europe == {ids["Luxembourg"], ids["Europe"]}, "a region keeps its countries"
    assert [i["id"] for i in get_items(date=day, places=places_for("United States"))] == [ids["United States"]]
    assert get_item_stats(date=day, places=places_for("Global"))["total"] == 1
    assert {"Luxembourg", "Europe", "United States", "Global"} <= set(get_geographies())

    client = TestClient(main.app, base_url="http://testserver")
    page = client.get(f"/feed?date={day}&place=Europe").text
    assert "Geo Luxembourg" in page and "Geo United States" not in page and "Geo None" not in page
    assert 'name="place"' in page and '<option value="Luxembourg"' in page
    assert 'data-lucide="map-pin"' in page and 'data-place="luxembourg|europe"' in page
    listed = client.get(f"/items?date={day}&place=Luxembourg")
    assert "place=Luxembourg" in listed.headers["HX-Push-Url"] and "Geo Europe" not in listed.text
    assert "Geo None" in client.get(f"/feed?date={day}").text, "all places by default, untagged ones too"
    detail = client.get(f"/items/{ids['United States']}").text
    assert "United States" in detail and "map-pin" in detail
    assert "map-pin" not in client.get(f"/items/{ids[None]}").text, "older signals: no place shown"
    print("✔ Geography verified (country, region or Global; Place filter with regions; chips; static data).")


def test_recommended(dummy_item):
    """Recommended (the feed's default sort): the stored score fading with age, plus Useful votes, clicks through to
    the original article (counted by /go/<id>) and views. Scores never change; nothing is hidden."""
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    from aidwatch import main, ranking
    from aidwatch.db import get_feedback_counts, get_item_by_id, get_items, insert_item, set_item_review, set_vote

    # The arithmetic: half the score after HALF_LIFE_DAYS; undated counts as that old; the boost is capped
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    fresh = {"total_score": 80, "published_at": now.isoformat(), "date_source": "article"}
    assert ranking.rank(fresh, None, now) == 80
    old = {**fresh, "published_at": (now - timedelta(days=ranking.HALF_LIFE_DAYS)).isoformat()}
    assert ranking.rank(old, None, now) == 40
    assert ranking.rank({**fresh, "date_source": "unknown"}, None, now) == 40, "undated never looks new"
    assert ranking.rank({**fresh, "published_at": "2026-12-01T12:00:00"}, None, now) == 80, "naive = UTC"
    assert ranking.rank(fresh, {"likes": 1}, now) == 80 + ranking.VOTE_POINTS
    assert ranking.rank(fresh, {"dislikes": 1}, now) == 80 - ranking.VOTE_POINTS
    assert ranking.rank(fresh, {"clicks": 1}, now) == 80 + ranking.CLICK_POINTS
    assert ranking.rank(fresh, {"views": 1}, now) == 80 + ranking.VIEW_POINTS
    assert ranking.boost({"likes": 50, "clicks": 50}) == ranking.MAX_BOOST
    assert ranking.boost({"dislikes": 50}) == -ranking.MAX_BOOST
    assert ranking.order([{**fresh, "id": 1}, {**fresh, "id": 2}], {}, now) == [2, 1], "ties: newest first"

    # Four signals on one day: an old high score, a fresh middling one, a lower one the team liked and read,
    # and one the team found Not useful
    day, today = "2001-05-03", datetime.now(timezone.utc)

    def add(name, score, age_days):
        return insert_item({**dummy_item, "canonical_url": f"https://rank.example/{name}", "title": f"Rank {name}",
                            "ingested_date": day, "total_score": score,
                            "published_at": (today - timedelta(days=age_days)).isoformat()})
    old_id, fresh_id = add("old", 90, 30), add("fresh", 60, 0)
    liked_id, disliked_id = add("liked", 50, 0), add("disliked", 65, 0)
    set_vote(liked_id, "user", 1)
    set_vote(disliked_id, "user", -1)

    # A click through: counted once per viewer, then redirected to the article itself. A visitor counts from the
    # request that brings back the key of their first page; a client that keeps no cookie, or a prefetch, never does
    client = TestClient(main.app, base_url="http://testserver")
    client.get("/feed")
    went = client.get(f"/go/{liked_id}", follow_redirects=False)
    assert went.status_code == 302 and went.headers["location"] == "https://rank.example/liked"
    client.get(f"/go/{liked_id}", follow_redirects=False)
    other = TestClient(main.app, base_url="http://testserver")
    other.get("/feed")
    other.get(f"/go/{liked_id}", follow_redirects=False, headers={"Purpose": "prefetch"})
    assert get_feedback_counts([liked_id])[liked_id]["clicks"] == 1, "a prefetch is not a click"
    other.get(f"/go/{liked_id}", follow_redirects=False)
    went = TestClient(main.app, base_url="http://testserver").get(f"/go/{liked_id}", follow_redirects=False)
    assert went.status_code == 302, "a client that keeps no cookie still gets to the article"
    assert get_feedback_counts([liked_id])[liked_id]["clicks"] == 2, "once per viewer, never without a cookie"
    assert client.get("/go/999999", follow_redirects=False).status_code == 404
    bad_id = insert_item({**dummy_item, "canonical_url": "javascript:alert(1)", "title": "Rank bad",
                          "ingested_date": "2001-05-04"})
    assert client.get(f"/go/{bad_id}", follow_redirects=False).status_code == 404, "only web addresses"
    set_item_review(bad_id, "rejected")
    rejected_id = insert_item({**dummy_item, "canonical_url": "https://rank.example/rejected", "title": "Rank rejected",
                               "ingested_date": "2001-05-04"})
    set_item_review(rejected_id, "rejected")
    assert client.get(f"/go/{rejected_id}", follow_redirects=False).status_code == 404, "visitors: not a rejected one"

    # liked 50 + 8 (vote) + 4 x log2(3) (clicks) = 64 > fresh 60 > disliked 65 - 8 = 57 > old 90 x 0.5^(30/14) = 20
    order = [i["id"] for i in get_items(date=day, sort="recommended", limit=10)]
    assert order == [liked_id, fresh_id, disliked_id, old_id], order
    assert [i["id"] for i in get_items(date=day, sort="recommended", limit=2, offset=2)] == [disliked_id, old_id]
    assert [i["id"] for i in get_items(date=day, sort="score", limit=10)] == [old_id, disliked_id, fresh_id, liked_id]

    # However many signals a filter keeps, ranking them sends no list of their ids: with SQLite allowed 3 variables
    # per query here, the day's 4 signals still rank (sending their 4 ids at once, as before, fails)
    from aidwatch.db import get_backend
    from aidwatch.db.sqlite import SQLiteBackend
    rows = {r["id"]: r for r in get_backend().get_rank_rows(None, None, None, day, None, None, None, False)}
    assert rows[liked_id]["likes"] == 1 and rows[liked_id]["clicks"] == 2 and rows[disliked_id]["dislikes"] == 1
    real_connect = SQLiteBackend._connect

    def few_variables(self):
        conn = real_connect(self)
        conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 3)
        return conn
    SQLiteBackend._connect = few_variables
    try:
        assert [i["id"] for i in get_items(date=day, sort="recommended", limit=2)] == [liked_id, fresh_id]
    finally:
        SQLiteBackend._connect = real_connect
    assert get_item_by_id(liked_id)["total_score"] == 50, "the score itself never changes"

    # The feed: Recommended by default (left out of the address), with its explanation next to the Sort
    feed = client.get(f"/feed?date={day}").text
    titles = ["Rank liked", "Rank fresh", "Rank disliked", "Rank old"]
    assert sorted(titles, key=feed.index) == titles, "Recommended is the default"
    assert '<option value="recommended" selected>Recommended</option>' in feed
    assert "What the Recommended sort does" in feed and "info-tip-end" in feed and "scores never change" in feed
    by_score = client.get(f"/feed?date={day}&sort=score").text
    assert by_score.index("Rank old") < by_score.index("Rank liked"), "Best score is still there"
    listed = client.get(f"/items?date={day}&sort=recommended")
    assert "sort=" not in listed.headers["HX-Push-Url"], "the default is left out of the address"
    assert 'data-rank="' in feed

    # The detail view links through /go/ and shows how many read the original
    detail = client.get(f"/items/{liked_id}").text
    assert f'href="/go/{liked_id}"' in detail and "2 read the original" in detail
    assert "How the score is calculated" in detail, "the score tooltip uses the same info_tip"
    assert "read the original" not in client.get(f"/items/{fresh_id}").text, "hidden while nobody clicked"
    print("✔ Recommended verified (score fading with age, votes, clicks through counted by /go/, views; default sort).")


def test_next_steps(dummy_item):
    """Logged-in users flag what they would do with a signal; everyone sees who flagged what; the feed filters by
    flag; each flag moves a signal up the Recommended order."""
    from fastapi.testclient import TestClient
    from aidwatch import main, ranking
    from aidwatch.db import get_flags, get_item_stats, get_items, insert_item
    from aidwatch.next_steps import STEP_KEYS, step_keys, steps_for
    from aidwatch.web.routes.feed import describe_filters, feed_filters

    assert STEP_KEYS == ("write", "dig", "info")
    assert steps_for("any") == list(STEP_KEYS) and steps_for("dig") == ["dig"] and steps_for("all") is None
    assert steps_for("nonsense") is None and feed_filters(step="nonsense")["step"] == "all"
    assert step_keys({"info": ["a"], "write": ["b"]}) == "write|info" and step_keys(None) == ""
    assert "flagged: Worth digging into" in describe_filters(feed_filters(step="dig"))
    assert ranking.boost({"flags": 2}) == 2 * ranking.FLAG_POINTS

    keys = ("SESSION_SECRET", "ADMIN_PASSWORD", "USER_USERNAME", "USER_PASSWORD", "REQUIRE_LOGIN")
    saved_env = {k: os.environ.get(k) for k in keys}
    for k in ("USER_USERNAME", "USER_PASSWORD", "REQUIRE_LOGIN"):
        os.environ.pop(k, None)
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="steps-test-passphrase")
    same_site = {"origin": "http://testserver"}
    try:
        day = "2001-06-07"
        flagged_id = insert_item({**dummy_item, "canonical_url": "https://steps.example/a", "title": "Steps flagged",
                                  "ingested_date": day, "total_score": 50.0})
        plain_id = insert_item({**dummy_item, "canonical_url": "https://steps.example/b", "title": "Steps plain",
                                "ingested_date": day, "total_score": 52.0})

        # Visitors: no flagging, a link to log in
        visitor = TestClient(main.app, base_url="http://testserver")
        refused = visitor.post(f"/items/{flagged_id}/step", data={"step": "write"}, headers=same_site)
        assert refused.status_code == 401 and refused.headers["hx-redirect"].startswith("/login?next=")
        assert "Log in to flag" in visitor.get(f"/items/{flagged_id}").text

        # A user and the admin flag it; the same flag again takes it back; several flags at once
        user = TestClient(main.app, base_url="http://testserver")
        user.post("/login", data={"username": "user", "password": "user"}, headers=same_site)
        admin = TestClient(main.app, base_url="http://testserver")
        admin.post("/login", data={"username": "admin", "password": "steps-test-passphrase"}, headers=same_site)
        detail = user.get(f"/items/{flagged_id}").text
        assert 'hx-post="/items/%d/step"' % flagged_id in detail and "I&#39;d write about it" in detail
        flagged = user.post(f"/items/{flagged_id}/step", data={"step": "write"}, headers=same_site)
        assert flagged.status_code == 200 and 'step-btn" aria-pressed="true"' in flagged.text
        assert "user</span> · I&#39;d write about it" in flagged.text, "everyone sees who flagged what"
        user.post(f"/items/{flagged_id}/step", data={"step": "dig"}, headers=same_site)
        user.post(f"/items/{flagged_id}/step", data={"step": "dig"}, headers=same_site)   # taken back
        admin.post(f"/items/{flagged_id}/step", data={"step": "write"}, headers=same_site)
        admin.post(f"/items/{flagged_id}/step", data={"step": "info"}, headers=same_site)
        assert get_flags([flagged_id])[flagged_id] == {"write": ["user", "admin"], "info": ["admin"]}
        assert user.post(f"/items/{flagged_id}/step", data={"step": "maybe"}, headers=same_site).status_code == 400
        assert user.post("/items/999999/step", data={"step": "write"}, headers=same_site).status_code == 404
        assert user.post(f"/items/{flagged_id}/step", data={"step": "write"}).status_code == 403, "cross-site check"
        user.post(f"/items/{flagged_id}/step", data={"step": "write"}, headers=same_site)   # the user takes it back
        user.post(f"/items/{flagged_id}/step", data={"step": "write"}, headers=same_site)   # and sets it again

        # Seen by a visitor too: names in the detail, counts on the card
        seen = visitor.get(f"/items/{flagged_id}").text
        assert "admin, user</span> · I&#39;d write about it" in seen or "user, admin</span> · I&#39;d write about it" in seen
        assert "hx-post=\"/items/%d/step\"" % flagged_id not in seen, "visitors cannot flag"
        feed = visitor.get(f"/feed?date={day}").text
        card = feed.split(f'id="card-steps-{flagged_id}"')[1].split("</span>\n  </span>")[0]
        assert 'data-lucide="pen-line"' in card and 'data-lucide="message-square-plus"' in card
        assert 'data-steps="write|info"' in feed and f'id="card-steps-{plain_id}"' in feed

        # The feed's Next step filter, in the address; its counts follow
        assert [i["id"] for i in get_items(date=day, steps=steps_for("any"))] == [flagged_id]
        assert get_items(date=day, steps=steps_for("dig")) == []
        assert get_item_stats(date=day, steps=steps_for("info"))["total"] == 1
        only = visitor.get(f"/items?date={day}&step=write")
        assert "step=write" in only.headers["HX-Push-Url"] and "Steps plain" not in only.text and "Steps flagged" in only.text
        assert '<option value="any">Any flag</option>' in feed and 'aria-label="Next step"' in feed

        # Recommended: the flagged signal passes the plain one despite its lower score
        assert [i["id"] for i in get_items(date=day, sort="recommended")] == [flagged_id, plain_id]
        assert "next step" in feed, "the Recommended tooltip says so"

        # Flagged in the detail view over the feed: the card's chip follows
        synced = admin.post(f"/items/{plain_id}/step", data={"step": "dig"},
                            headers={**same_site, "HX-Current-URL": "http://testserver/feed"}).text
        assert f'id="card-steps-{plain_id}"' in synced and 'hx-swap-oob="true"' in synced
        assert "Steps flagged" in admin.get("/review").text and "data-steps-chip" in admin.get("/review").text
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Next steps verified (flags per user, shared names, card chips, Next step filter, Recommended boost).")


def test_newsletter_picks(dummy_item):
    """A new issue starts with the period's top picks (views, then Useful minus Not useful votes, then score);
    an admin adds at most MAX_ADDED by hand and can remove picks; the email links each signal to the app."""
    import json
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.db import (
        delete_newsletter, get_newsletter, get_newsletters, insert_item, record_view, set_item_review, set_vote,
    )
    from aidwatch.newsletter import MAX_ADDED, interest_score, issue_items, render_markdown, top_picks

    assert interest_score({"views": 3, "likes": 2, "dislikes": 1}) == 5 and interest_score({}) == 0
    rows = [{"id": 1, "total_score": 90, "feedback": {"views": 0, "net": 0}},
            {"id": 2, "total_score": 10, "feedback": {"views": 4, "likes": 1, "net": 1}},
            {"id": 3, "total_score": 99, "feedback": {"views": 9, "dislikes": 3, "likes": 1, "net": -2}}]
    assert [r["id"] for r in top_picks(rows, 2)] == [2, 1], "read and useful first; mostly Not useful never"

    day = "2001-03-05"   # a period of its own, so signals from other tests do not compete
    ids = []
    for n in range(9):
        ids.append(insert_item({**dummy_item, "canonical_url": f"https://picks.example/{n}", "title": f"Pick {n}",
                                "ingested_date": day, "published_at": f"{day}T08:00:00", "total_score": 50.0 + n,
                                "story_id": None}))
    for viewer in range(6):
        record_view(ids[0], f"visitor:{viewer}")          # the most read: interest 6
    for viewer in range(3):
        record_view(ids[1], f"visitor:{viewer}")
    set_vote(ids[1], "user", 1)                            # read and found useful: 3 + 2
    set_vote(ids[2], "user", 1)
    set_vote(ids[8], "user", -1)                           # best score, but found not useful
    set_item_review(ids[7], "rejected")                   # rejected: never in an issue

    saved = {k: os.environ.get(k) for k in ("ADMIN_USERNAME", "ADMIN_PASSWORD", "APP_URL")}
    os.environ.update({"ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "a-much-longer-passphrase",
                       "APP_URL": "https://watch.example.com/"})
    same_site = {"origin": "http://testserver"}
    try:
        client = TestClient(main.app, base_url="http://testserver")
        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"}, headers=same_site)
        assert "Top 5" in client.get("/newsletters").text
        client.post("/newsletters", data={"date_from": day, "date_to": day, "top": "3"}, headers=same_site)
        issue = get_newsletter(get_newsletters()[0]["id"])
        picked = issue_items(issue)
        assert [i["item_id"] for i in picked] == [ids[0], ids[1], ids[2]], "views + 2 per vote, then score"
        assert all(i["pick"] == "auto" for i in picked)
        page = client.get(f"/newsletters/{issue['id']}").text
        assert "Top pick" in page and 'id="nl-search"' in page and f"of {MAX_ADDED}" in page
        assert "flex flex-wrap sm:flex-nowrap" in page, "on phones the buttons wrap, not past the screen's edge"
        assert "Pick 6" in page and "Pick 7" not in page, "the period's other signals, never a rejected one"

        # Remove one pick, add four by hand: only MAX_ADDED are kept, with a message
        def save(item_ids):
            return client.post(f"/newsletters/{issue['id']}", headers=same_site, follow_redirects=False, data={
                "title": "Picks", "intro": "", "item_id": [str(i) for i in item_ids],
                "item_title": ["" for _ in item_ids], "item_summary": ["" for _ in item_ids]})
        save([ids[0], ids[2], ids[3], ids[4], ids[5], ids[6]])
        entries = issue_items(get_newsletter(issue["id"]))
        assert [(e["item_id"], e["pick"]) for e in entries] == \
            [(ids[0], "auto"), (ids[2], "auto"), (ids[3], "manual"), (ids[4], "manual"), (ids[5], "manual")]
        assert f"At most {MAX_ADDED} signals can be added by hand" in client.get(f"/newsletters/{issue['id']}").text
        save([ids[0], ids[7]])
        assert [e["item_id"] for e in issue_items(get_newsletter(issue["id"]))] == [ids[0]], "rejected refused"

        # The email and the exports link each signal to the app (APP_URL, else the address the admin uses)
        html = client.get(f"/newsletters/{issue['id']}/export.html").text
        assert f'href="https://watch.example.com/signal/{ids[0]}"' in html and "Open AI &amp; Data Watch" in html
        assert f"https://watch.example.com/signal/{ids[0]}" in client.get(f"/newsletters/{issue['id']}/export.md").text
        os.environ.pop("APP_URL")
        assert f'href="http://testserver/signal/{ids[0]}"' in client.get(f"/newsletters/{issue['id']}/export.html").text
        assert "/signal/" not in render_markdown(get_newsletter(issue["id"])), "no address known: no link"
        delete_newsletter(issue["id"])
    finally:
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Newsletter picks verified (top picks by interest, added by hand up to the limit, links to the app).")


def test_feedback(dummy_item):
    """Users (user / user by default) and the admin like or dislike signals; views count once per viewer."""
    import re
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.auth import authenticate
    from aidwatch.db import get_feedback_counts, get_items, insert_item, set_item_review
    from aidwatch.feedback import summarise

    keys = ("SESSION_SECRET", "ADMIN_PASSWORD", "USER_USERNAME", "USER_PASSWORD", "REQUIRE_LOGIN")
    saved_env = {k: os.environ.get(k) for k in keys}
    for k in ("USER_USERNAME", "USER_PASSWORD", "REQUIRE_LOGIN"):
        os.environ.pop(k, None)
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="feedback-test-passphrase")
    same_site = {"origin": "http://testserver"}
    try:
        assert authenticate("user", "user") == "user" and authenticate("admin", "feedback-test-passphrase") == "admin"
        assert authenticate("user", "wrong") is None and authenticate("admin", "admin") is None
        liked_id = insert_item({**dummy_item, "canonical_url": "https://example.com/feedback-a", "title": "Liked one",
                                "total_score": 41.0})
        other_id = insert_item({**dummy_item, "canonical_url": "https://example.com/feedback-b", "title": "Other one",
                                "total_score": 99.0})
        assert summarise({}) == {"likes": 0, "dislikes": 0, "views": 0, "clicks": 0, "flags": 0, "net": 0,
                                 "approval": None}

        # Visitors: counts and a link to log in. A view counts once per visitor, from the request that brings back
        # the key their first page gave them
        visitor = TestClient(main.app, base_url="http://testserver")
        visitor.get("/feed")
        page = visitor.get(f"/signal/{liked_id}").text
        assert "Log in to vote" in page and "hx-post=\"/items/" not in page.split("data-feedback")[1][:2000]
        views = lambda html: re.findall(r"(\d+) views?\s*</span>", html)
        assert views(page) == ["1"]
        assert views(visitor.get(f"/items/{liked_id}").text) == ["1"], "the same visitor again: still one view"
        # A client that keeps no cookie (a bot, a link preview) is new on every request: it never counts, nor does a
        # prefetch
        for _ in range(3):
            TestClient(main.app, base_url="http://testserver").get(f"/signal/{liked_id}")
        second = TestClient(main.app, base_url="http://testserver")
        second.get("/")
        second.get(f"/signal/{liked_id}", headers={"Sec-Purpose": "prefetch"})
        assert views(visitor.get(f"/items/{liked_id}").text) == ["1"], "no cookie, or a prefetch: not a view"
        assert views(second.get(f"/signal/{liked_id}").text) == ["2"]
        refused = visitor.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site)
        assert refused.status_code == 401 and refused.headers["hx-redirect"].startswith("/login?next=")
        assert visitor.post(f"/items/{liked_id}/vote", data={"vote": "up"}).status_code == 403, "cross-site check"

        # A user logs in with user / user: votes, logs out, but no admin pages
        user = TestClient(main.app, base_url="http://testserver")
        assert user.post("/login", data={"username": "user", "password": "wrong"}, headers=same_site).status_code == 401
        assert user.post("/login", data={"username": "user", "password": "user"}, headers=same_site,
                         follow_redirects=False).status_code == 303
        home = user.get("/feed").text
        assert 'action="/logout"' in home and 'href="/settings"' not in home and "run-button-container" not in home
        assert user.get("/settings", follow_redirects=False).status_code == 303
        assert user.post("/run", headers=same_site).status_code == 403
        assert "You are logged in as user" in user.get("/login?next=/review").text
        detail = user.get(f"/items/{liked_id}").text
        assert 'hx-post="/items/%d/vote"' % liked_id in detail and 'aria-pressed="false"' in detail
        voted = user.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site)
        assert voted.status_code == 200 and 'vote-up vote-pop" aria-pressed="true"' in voted.text and "100% found it useful" in voted.text and "lightbulb" in voted.text and "thumbs-up" not in voted.text
        again = user.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site).text
        assert 'aria-pressed="true"' not in again, "the same vote again takes it back"
        user.post(f"/items/{liked_id}/vote", data={"vote": "down"}, headers=same_site)
        assert user.post(f"/items/{liked_id}/vote", data={"vote": "maybe"}, headers=same_site).status_code == 400
        assert user.post("/items/999999/vote", data={"vote": "up"}, headers=same_site).status_code == 404

        # The admin votes too; one vote each
        admin = TestClient(main.app, base_url="http://testserver")
        admin.post("/login", data={"username": "admin", "password": "feedback-test-passphrase"}, headers=same_site)
        admin.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site)
        user.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site)   # the user changes their mind
        counts = get_feedback_counts([liked_id, other_id])
        assert counts[liked_id]["likes"] == 2 and counts[liked_id]["dislikes"] == 0
        assert counts[liked_id]["views"] == 3 and other_id not in counts
        user.post(f"/items/{other_id}/vote", data={"vote": "down"}, headers=same_site)

        # Feed cards: logged-in users vote on the card itself, without opening it; visitors only see the counts
        cards = user.get("/feed?period=all&sort=liked").text
        card = cards.split(f'id="card-votes-{liked_id}"')[1].split('id="card-votes-')[0]
        assert 'vote-up" aria-pressed="true"' in card and '"place": "card"' in card, "the user's own vote is pressed"
        assert "data-card-votes" in cards and "from.closest('[data-card-votes]')" in open(
            os.path.join(os.path.dirname(__file__), "static", "js", "app.js"), encoding="utf-8").read(), "a vote does not open the card"
        on_card = user.post(f"/items/{other_id}/vote", data={"vote": "down", "place": "card"}, headers=same_site).text
        assert f'id="card-votes-{other_id}"' in on_card and "data-feedback" not in on_card.replace("data-feedback-", "")
        assert 'aria-pressed="true"' not in on_card, "the same vote on the card takes it back"
        user.post(f"/items/{other_id}/vote", data={"vote": "down", "place": "card"}, headers=same_site)
        from_feed = user.post(f"/items/{liked_id}/vote", data={"vote": "up"},
                              headers={**same_site, "HX-Current-URL": "http://testserver/feed?period=all"}).text
        assert f'id="card-votes-{liked_id}"' in from_feed and 'hx-swap-oob="true"' in from_feed, "the card follows"
        user.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site)
        assert "hx-swap-oob" not in user.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers={
            **same_site, "HX-Current-URL": f"http://testserver/signal/{liked_id}"}).text
        user.post(f"/items/{liked_id}/vote", data={"vote": "up"}, headers=same_site)
        as_visitor = visitor.get("/feed?period=all").text
        assert 'vote-static' in as_visitor and 'hx-post="/items/' not in as_visitor, "visitors: same buttons, no voting"

        # "Most liked" puts it first despite its lower score; cards and Review show the counts
        ranked = [i["id"] for i in get_items(sort="liked", limit=500)]
        assert ranked[0] == liked_id and ranked[-1] == other_id
        feed = admin.get("/feed?period=all&sort=liked").text
        assert "Most useful" in feed and feed.index("Liked one") < feed.index(dummy_item["title"]), "before better scores"
        assert f'id="card-votes-{liked_id}"' in feed, "the admin votes on cards too"
        set_item_review(liked_id, "pending")
        assert "data-feedback-chip" in admin.get("/review").text

        # User logins can be turned off; REQUIRE_LOGIN lets users in
        os.environ["USER_PASSWORD"] = ""
        assert authenticate("user", "") is None
        os.environ.pop("USER_PASSWORD")
        os.environ["REQUIRE_LOGIN"] = "1"
        assert user.get("/feed", follow_redirects=False).status_code == 200
        assert visitor.get("/feed", follow_redirects=False).status_code == 303
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Feedback verified (user login, Useful / Not useful, one view per viewer, Most useful, counts on cards).")


def test_security(dummy_item):
    from aidwatch.parser import canonicalize_url
    from aidwatch.security import LoginThrottle, is_same_origin, production_problems, safe_markdown

    # Untrusted text rendered as Markdown cannot inject markup or script links
    html = safe_markdown("### [<script>alert(1)</script>](javascript:alert(1))\n\n> A <img src=x onerror=alert(1)> & co\n\n[ok](https://example.com/a?b=1&c=2)")
    assert "<script" not in html and "<img" not in html and "javascript:" not in html
    assert "&lt;script&gt;" in html and "<blockquote>" in html
    assert 'href="https://example.com/a?b=1&amp;c=2"' in html
    assert canonicalize_url("javascript:alert(1)") == "" and canonicalize_url("data:text/html,x") == ""

    # Where a form post comes from
    host = {"host": "watch.example.com"}
    assert is_same_origin({**host, "origin": "https://watch.example.com"})
    assert not is_same_origin({**host, "origin": "https://evil.example.com"})
    assert not is_same_origin({**host, "origin": "null"})
    assert is_same_origin({**host, "sec-fetch-site": "same-origin"})
    assert not is_same_origin({**host, "sec-fetch-site": "cross-site"})
    assert is_same_origin({**host, "referer": "https://watch.example.com/settings"})
    assert not is_same_origin(host)
    assert is_same_origin({"host": "app:8000", "origin": "https://watch.example.com"}, {"watch.example.com"})

    throttle = LoginThrottle(max_failures=3, window_seconds=60)
    for _ in range(3):
        assert throttle.retry_after("1.2.3.4", now=100) == 0
        throttle.record_failure("1.2.3.4", now=100)
    assert throttle.retry_after("1.2.3.4", now=110) == 50 and throttle.retry_after("5.6.7.8", now=110) == 0
    assert throttle.retry_after("1.2.3.4", now=161) == 0

    # The clean-up of old entries, once many addresses have failed, does not break the next failure
    crowded = LoginThrottle(max_failures=3, window_seconds=60)
    for n in range(10001):
        crowded.record_failure(f"10.0.{n // 256}.{n % 256}", now=0)
    crowded.record_failure("9.9.9.9", now=1000)
    assert list(crowded._failures) == ["9.9.9.9"]

    # Behind a proxy, a made-up first X-Forwarded-For entry does not give a fresh login counter
    from aidwatch.security import client_address
    forged = {"x-forwarded-for": "6.6.6.6, 203.0.113.9"}
    saved_proxy = os.environ.get("FORWARDED_ALLOW_IPS")
    os.environ["FORWARDED_ALLOW_IPS"] = "*"
    assert client_address(forged, "172.17.0.1") == "203.0.113.9" and client_address({}, "172.17.0.1") == "172.17.0.1"
    os.environ["FORWARDED_ALLOW_IPS"] = "10.0.0.5"
    assert client_address(forged, "203.0.113.9") == "203.0.113.9"
    os.environ.pop("FORWARDED_ALLOW_IPS")
    if saved_proxy is not None:
        os.environ["FORWARDED_ALLOW_IPS"] = saved_proxy

    test_outbound_fetching()

    saved = {k: os.environ.get(k) for k in ("SESSION_SECRET", "ADMIN_PASSWORD", "REQUIRE_LOGIN", "USER_PASSWORD")}
    try:
        os.environ.update(SESSION_SECRET="change-me", ADMIN_PASSWORD="admin", USER_PASSWORD="user")
        assert len(production_problems()) == 3
        os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="a-much-longer-passphrase", USER_PASSWORD="")
        assert production_problems() == [], "an empty USER_PASSWORD turns user logins off"
        os.environ["USER_PASSWORD"] = "another-long-passphrase"
        assert production_problems() == []
        print("✔ Hardening helpers verified (safe Markdown, origin check, login throttle, production checks).")

        # Through the web app itself
        from fastapi.testclient import TestClient
        from aidwatch import main
        from aidwatch.web.routes import auth as auth_routes
        from aidwatch.db import insert_item

        today = dummy_item["ingested_date"]
        xss_id = insert_item({**dummy_item, "canonical_url": "https://example.com/xss",
                              "title": "<script>alert('x')</script> Breaking", "summary": "<img src=x onerror=alert(1)>"})
        client = TestClient(main.app, base_url="http://testserver")
        same_site = {"origin": "http://testserver"}

        assert client.get("/healthz").json() == {"status": "ok"}
        page = client.get(f"/signal/{xss_id}")
        assert page.status_code == 200 and "<script>alert" not in page.text and "<img src=x" not in page.text
        assert page.headers["x-frame-options"] == "DENY" and "content-security-policy" in page.headers
        assert client.get("/docs").status_code == 404
        # The Digest tab is gone
        assert client.get("/digest/2026-11-20").status_code == 404
        assert "Digest" not in client.get("/feed").text

        login = {"username": "admin", "password": "a-much-longer-passphrase"}
        assert client.post("/login", data=login, headers={"origin": "https://evil.example.com"}).status_code == 403
        assert client.post("/login", data=login).status_code == 403  # no origin information at all
        assert client.post("/run", headers=same_site).status_code == 403  # not logged in

        auth_routes.login_throttle = LoginThrottle(max_failures=3, window_seconds=60)
        for _ in range(3):
            assert client.post("/login", data={**login, "password": "wrong"}, headers=same_site).status_code == 401
        assert client.post("/login", data=login, headers=same_site).status_code == 429
        auth_routes.login_throttle = LoginThrottle()

        # The toolbox is the home page; the Overview, the feed and its partial live under /overview, /feed, /items
        home = client.get("/")
        assert home.status_code == 200 and 'href="/feed"' in home.text and "News Watch" in home.text
        assert "Overview" in client.get("/overview").text
        # Prospects and Runs are admin only; visitors see when the feed was last updated instead
        assert 'href="/prospects"' not in home.text and 'href="/runs"' not in home.text
        assert "Last updated" in home.text or "Not updated yet" in home.text
        assert client.get("/prospects", follow_redirects=False).status_code == 303
        assert client.get("/prospects/company/acme", follow_redirects=False).status_code == 303
        assert client.get("/runs", follow_redirects=False).status_code == 303
        assert client.get("/runs/history").status_code == 403 and client.get("/runs/live").status_code == 403
        assert client.get("/runs/health").status_code == 403
        assert client.post("/settings/sources/test", data={"kind": "feed"}, headers=same_site).status_code == 403
        # Visitors never see a draft overview, even by its address
        from aidwatch.db import get_latest_briefing, save_briefing
        draft_id = save_briefing({"period": "7d", "date_from": today, "date_to": today, "title": "Secret draft title",
                                  "overview": "", "body": "", "sources_json": "[]", "llm_model": "fake", "created_at": today})
        assert "Secret draft title" not in client.get(f"/?id={draft_id}").text
        assert client.get("/overview").status_code == 200
        assert client.get("/feed").status_code == 200 and 'id="filter-form"' in client.get("/feed").text

        os.environ["REQUIRE_LOGIN"] = "1"
        assert client.get("/feed", follow_redirects=False).status_code == 303
        closed = client.get("/", follow_redirects=False)
        assert closed.status_code == 303 and closed.headers["location"].startswith("/login")
        assert client.get("/healthz").status_code == 200 and client.get("/login").status_code == 200
        assert client.post("/login", data=login, headers=same_site, follow_redirects=False).status_code == 303
        assert client.get("/", follow_redirects=False).status_code == 200
        assert client.get("/settings", follow_redirects=False).status_code == 200
        assert client.get("/runs").status_code == 200 and client.get("/prospects").status_code == 200
        assert "Sources" in client.get("/runs").text and client.get("/runs/health").status_code == 200
        draft_page = client.get(f"/?id={draft_id}").text
        assert "Secret draft title" in draft_page and "/publish" in draft_page
        assert "Secret draft title" in client.get("/overview").text   # the waiting draft is pointed out to admins
        tested = client.post("/settings/sources/test", data={"kind": "feed", "rss_url[]": ""}, headers=same_site)
        assert tested.status_code == 200 and "Enter an address" in tested.text
        # Review: Reject asks for a reason, the reason is kept and shown; the page has keyboard shortcuts
        review_page = client.get("/review").text
        assert 'data-reason="duplicate"' in review_page and "js/pages/review.js" in review_page
        assert "In the feed" in review_page and "Approve" not in review_page
        assert "Keyboard shortcuts" in review_page and 'data-reason="low_score"' not in review_page
        done = client.post(f"/items/{xss_id}/review", data={"status": "rejected", "reason": "promotional",
                                                            "chip_apart": "1"}, headers=same_site)
        assert done.status_code == 200 and ">Promotional</span>" in done.text
        from aidwatch.db import get_item_by_id as _item
        assert _item(xss_id)["reject_reason"] == "promotional"
        client.post(f"/items/{xss_id}/review", data={"status": "pending"}, headers=same_site)
        assert _item(xss_id)["reject_reason"] is None
        # A new newsletter issue starts with an introduction drafted from the published Overview of its period
        from aidwatch.db import delete_newsletter, get_newsletter, get_newsletters
        assert client.post("/newsletters", data={"date_from": today, "date_to": today}, headers=same_site,
                           follow_redirects=False).status_code == 303
        issue = get_newsletter(get_newsletters()[0]["id"])
        assert issue["intro"] == "Agents moved fast."
        edit_page = client.get(f"/newsletters/{issue['id']}").text
        assert "Draft from the Overview" in edit_page and "grouped by theme" in edit_page
        from aidwatch.db import update_newsletter
        update_newsletter(issue["id"], issue["title"], "Old intro", issue["items_json"])
        client.post(f"/newsletters/{issue['id']}/intro", headers=same_site)
        assert get_newsletter(issue["id"])["intro"] == "Agents moved fast."
        # A period with no signal in the feed: no issue (it could only be deleted), a message instead
        count = len(get_newsletters())
        refused = client.post("/newsletters", data={"date_from": "2001-01-01", "date_to": "2001-01-02"},
                              headers=same_site)
        assert len(get_newsletters()) == count
        assert "No signal in the feed from 2001-01-01 to 2001-01-02" in refused.text
        # No overview for the period: the draft is left as it was, with a message
        insert_item({**dummy_item, "canonical_url": "https://example.com/older-period", "title": "An older signal",
                     "ingested_date": "2001-01-01", "published_at": "2001-01-01T08:00:00"})
        update_newsletter(issue["id"], issue["title"], "Old intro", issue["items_json"])
        client.post("/newsletters", data={"date_from": "2001-01-01", "date_to": "2001-01-02"}, headers=same_site)
        old = get_newsletters()[0]
        assert old["id"] != issue["id"] and get_newsletter(old["id"])["intro"] == ""
        msg = client.post(f"/newsletters/{old['id']}/intro", headers=same_site).text
        assert "No published Overview covers this period" in msg
        assert "Add some from the list below" in msg, "a removed signal goes back to the list below"
        # An older draft whose period has nothing left to add does not point to an empty list
        from aidwatch.db import create_newsletter
        empty = create_newsletter("Empty", "1999-01-01", "1999-01-02", "[]")
        assert "Add some from the list below" not in client.get(f"/newsletters/{empty}").text
        delete_newsletter(empty)
        assert "Nothing is emailed until you press Send" in client.get("/newsletters").text
        delete_newsletter(issue["id"])
        delete_newsletter(old["id"])
        admin_home = client.get("/overview").text
        assert 'href="/runs"' in admin_home and "Last updated" not in admin_home
        assert 'href="/prospects"' in client.get("/").text   # Prospect Watch's tile (shown in the test config)
    finally:
        for key, value in saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Web hardening verified (signal escaping, cross-site posts refused, login lockout, login-only mode).")


def test_dates_and_sources(cfg, test_db):
    """Publication dates come from the article itself; search results are credited to their publisher."""
    import json
    import time
    from aidwatch import ingest
    from aidwatch.db import get_ingestion_runs, get_items
    from aidwatch.diversity import DISCOVERED_SOURCE, cap_per_source
    from aidwatch.llm.base import fit_to_taxonomy
    from aidwatch.parser import choose_published_date, page_published_date, parse_date_to_utc
    from aidwatch.prospects import ProspectPipeline
    from aidwatch.scorer import UNKNOWN_DATE_RECENCY

    now = datetime.now(timezone.utc).replace(microsecond=0)
    may = datetime(2026, 5, 3, tzinfo=timezone.utc)

    # Feed dates are UTC: read as such, not as the machine's local time
    assert parse_date_to_utc(time.strptime("2026-05-03 10:00", "%Y-%m-%d %H:%M")) == may.replace(hour=10)

    # The earliest credible date wins: a search or feed date is often when the article was found or updated
    assert choose_published_date(article=may, search=now, now_utc=now) == (may, "article")
    assert choose_published_date(article=now, feed=may, now_utc=now) == (may, "feed")
    assert choose_published_date(search=now, now_utc=now) == (now, "search")
    # A page that gives only the day agrees with a timed feed date on that day: the feed's time is kept
    timed = now.replace(hour=9, minute=30)
    assert choose_published_date(article=now.replace(hour=0, minute=0, second=0), feed=timed, now_utc=now) == (timed, "feed")
    # Impossible dates are ignored
    assert choose_published_date(feed=datetime(1970, 1, 1, tzinfo=timezone.utc), now_utc=now) == (None, "unknown")
    assert choose_published_date(article=now + timedelta(days=30), now_utc=now) == (None, "unknown")

    # The page's structured date is read; a date printed in the text is not
    page = """<html><head><title>Old report</title>
      <script type="application/ld+json">{"@type": "NewsArticle", "datePublished": "2026-05-03T08:00:00Z"}</script>
      </head><body><article><p>Updated on 19 November 2026.</p></article></body></html>"""
    assert page_published_date(page).date() == may.date()
    assert page_published_date("<html><body><p>Posted 19 November 2026</p></body></html>") is None
    # The page's time and time zone are kept: 23:30 in New York is 04:30 UTC the next day
    ny = '<html><head><meta property="article:published_time" content="2026-11-19T23:30:00-05:00"></head><body></body></html>'
    assert page_published_date(ny) == datetime(2026, 11, 20, 4, 30, tzinfo=timezone.utc)
    # A day-only page date counts as the whole day in the age check, and agrees with a feed time in another zone
    from aidwatch.parser import is_too_old
    edge_now = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    assert not is_too_old(datetime(2026, 11, 18, tzinfo=timezone.utc), "article", 48, edge_now)
    assert is_too_old(datetime(2026, 11, 17, tzinfo=timezone.utc), "article", 48, edge_now)
    assert is_too_old(datetime(2026, 11, 18, tzinfo=timezone.utc), "feed", 48, edge_now)
    late_feed = datetime(2026, 11, 19, 4, 30, tzinfo=timezone.utc)
    assert choose_published_date(article=datetime(2026, 11, 18, tzinfo=timezone.utc), feed=late_feed,
                                 now_utc=edge_now) == (late_feed, "feed")

    # Selections keep one source, or web search as a whole, from filling them
    picks = [{"source_name": "A"}] * 3 + [{"source_name": f"Blog {i}", "found_via": "DDG: X"} for i in range(3)] + [{"source_name": "B"}]
    capped = cap_per_source(picks, limit=10, per_source=2)
    assert [p["source_name"] for p in capped] == ["A", "A", "Blog 0", "Blog 1", "B"]
    assert sum(1 for p in capped if p.get("found_via")) == 2 and DISCOVERED_SOURCE

    # Tags outside the configured lists go to the catch-all entry
    assert fit_to_taxonomy("market & venture capital", cfg.themes) == "Market & Venture Capital"
    assert fit_to_taxonomy("Quantum Computing", cfg.themes) == "Other"
    assert fit_to_taxonomy("Aerospace", cfg.industries) == "Cross-Industry"

    # A full news run, offline: fake feeds, search, article pages and LLM
    ncfg = cfg.model_copy(deep=True)
    ncfg.max_age_hours = 48
    ncfg.sources.rss = [r for r in ncfg.sources.rss if "technologyreview" in r.url][:1] + \
        [ncfg.sources.rss[0].model_copy(update={"name": "Broken source", "url": "https://broken.example/feed"})]
    ncfg.sources.search_queries = ncfg.sources.search_queries[:1]
    query_name = ncfg.sources.search_queries[0].name
    ncfg.sources.search_queries[0].tier = "tier_1"   # a query can no longer raise its results' tier

    pages = {   # url -> (text, date the page declares)
        "https://www.technologyreview.com/2026/agents": ("Agents text " * 20, now - timedelta(hours=3)),
        "https://random.example/llm-news": ("LLM text " * 20, None),
        "https://random.example/old-listicle": ("Listicle " * 20, may),
        "https://www.technologyreview.com/feed-item": ("Feed text " * 20, None),
        "https://undated.example/post": ("Undated " * 20, None),
    }

    class FakeLLM:
        def analyze_item(self, raw_title, content_text, source_name, interest_profile, allowed_themes, allowed_industries):
            return {"title": raw_title, "summary": "Summary.", "theme": "Not a configured theme",
                    "industry": "Technology", "relevance_score": 80, "relevance_rationale": "Fits.", "llm_model": "fake/m"}

        def structured(self, prompt, schema, inputs):
            return None

    saved = ingest.news_search, ingest.extract_article
    try:
        ingest.news_search = lambda query, timelimit=None, max_results=5: [
            {"url": "https://www.technologyreview.com/2026/agents", "title": "Agents at work", "snippet": "",
             "publisher": "MIT TR (via news)", "search_date": now},
            {"url": "https://random.example/llm-news", "title": "New open model", "snippet": "",
             "publisher": "Random Blog", "search_date": now - timedelta(hours=1)},
            {"url": "https://random.example/old-listicle", "title": "Top models of 2026", "snippet": "",
             "publisher": "Random Blog", "search_date": now},
        ]
        ingest.extract_article = lambda url, fallback_snippet="": pages[url]
        pipeline = ingest.IngestionPipeline(ncfg, db_path=test_db, llm=FakeLLM())

        def fake_rss(name, url, tier):
            if "broken" in url:
                raise OSError("HTTP Error 403: Forbidden")
            return [
                {"source_name": name, "tier": tier, "url": "https://www.technologyreview.com/feed-item",
                 "title": "Feed item", "snippet": "", "listed_at": now - timedelta(hours=5), "listed_by": "feed"},
                {"source_name": name, "tier": tier, "url": "https://undated.example/post",
                 "title": "Undated post", "snippet": "", "listed_at": None, "listed_by": None},
                {"source_name": name, "tier": tier, "url": "https://www.technologyreview.com/very-old",
                 "title": "Very old", "snippet": "", "listed_at": now - timedelta(days=9), "listed_by": "feed"},
            ]
        pipeline.fetch_rss_items = fake_rss
        result = pipeline.run_pipeline(triggered_by="test")

        # A real feed with no entries today is healthy (no error); a page that is neither a feed nor lists articles fails
        saved_fetch = ingest.fetch_feed, ingest._http_get
        try:
            import feedparser
            empty_rss = '<?xml version="1.0"?><rss version="2.0"><channel><title>Quiet</title></channel></rss>'
            ingest.fetch_feed = lambda url, ua: feedparser.parse(empty_rss)
            assert ingest.IngestionPipeline.fetch_rss_items(pipeline, "Quiet", "https://quiet.example/feed", "tier_2") == []
            ingest.fetch_feed = lambda url, ua: feedparser.parse("<html><body><p>Nothing here</p></body></html>")
            ingest._http_get = lambda url: ("<html><body><p>Nothing here</p></body></html>", url)
            try:
                ingest.IngestionPipeline.fetch_rss_items(pipeline, "Empty page", "https://empty.example/", "tier_2")
                assert False, "a page without articles must be reported"
            except ValueError as e:
                assert "no article links" in str(e), e
            # A listing page that redirects keeps its article links under the new address
            listing = ('<html><body><a href="/en/insights/ai-in-banking-2026">How banks are deploying AI agents this year</a>'
                       '<a href="/en/about">About us and our offices worldwide</a></body></html>')
            ingest._http_get = lambda url: (listing, "https://firm.example/en/insights")
            links = ingest.IngestionPipeline.fetch_rss_items(pipeline, "Firm", "https://firm.example/insights", "tier_2")
            assert [i["url"] for i in links] == ["https://firm.example/en/insights/ai-in-banking-2026"], links
            # A listing page that now redirects to the home page is a dead source, not a page of articles
            home = '<html><body><a href="/about/team-and-offices">Meet our team and all our offices</a></body></html>'
            ingest._http_get = lambda url: (home, "https://firm.example/")
            try:
                ingest.IngestionPipeline.fetch_rss_items(pipeline, "Firm", "https://firm.example/insights", "tier_2")
                assert False, "a listing page redirected to the home page must be reported"
            except ValueError as e:
                assert "home page" in str(e), e
        finally:
            ingest.fetch_feed, ingest._http_get = saved_fetch
    finally:
        ingest.news_search, ingest.extract_article = saved

    assert result["status"] == "SUCCESS" and result["items_ingested"] == 4, result
    run = get_ingestion_runs(limit=1)[0]
    assert "Broken source" in run["errors_logged"] and "403" in run["errors_logged"]
    stats = json.loads(run["stats"])
    assert stats["sources_failed"] == 1 and stats["too_old"] == 2 and stats["too_old_by_article_date"] == 1, stats
    assert stats["dated_by_article"] == 1 and stats["dated_by_unknown"] == 1, stats

    # Source health: one row per configured source, from the run's per-source counts
    from aidwatch.health import source_health
    health = {r["name"]: r for r in source_health(ncfg, get_ingestion_runs(limit=5))}
    mit = health[ncfg.sources.rss[0].name]
    assert mit["status"] == "ok" and mit["latest"]["found"] == 3 and mit["latest"]["added"] == 2, mit
    assert mit["latest"]["too_old"] == 1 and mit["last_ok_at"]
    assert health["Broken source"]["status"] == "failed" and "403" in health["Broken source"]["latest"]["error"]
    assert health[query_name]["status"] == "ok" and health[query_name]["latest"]["added"] == 2, health[query_name]
    # A source switched off is not fetched, and shows as off
    off_cfg = ncfg.model_copy(deep=True)
    off_cfg.sources.rss[1].enabled = False
    assert {r["name"]: r["status"] for r in source_health(off_cfg, get_ingestion_runs(limit=5))}["Broken source"] == "off"
    calls = []
    off_pipeline = ingest.IngestionPipeline(off_cfg, db_path=test_db, llm=FakeLLM())
    off_pipeline.fetch_rss_items = lambda name, url, tier: calls.append(url) or []
    off_pipeline.fetch_duckduckgo_items = lambda *a, **k: []
    off_pipeline._collect_candidates(lambda u: None, lambda m: None, __import__("collections").Counter())
    assert calls == [off_cfg.sources.rss[0].url], calls

    by_url = {i["canonical_url"]: i for i in get_items(limit=50, query=None) if i.get("found_at")}
    known = by_url["https://www.technologyreview.com/2026/agents"]
    mit_name = ncfg.sources.rss[0].name
    assert known["source_name"] == mit_name and known["found_via"] is None and known["date_source"] == "article"
    assert known["tier_score"] == ncfg.tiers["tier_2"]
    assert known["theme"] == "Other"   # the fake model's theme is not in the configured list
    found = by_url["https://random.example/llm-news"]
    assert found["source_name"] == "Random Blog" and found["found_via"] == query_name
    assert found["tier_score"] == ncfg.tiers["tier_3"] and found["date_source"] == "search"
    assert "https://random.example/old-listicle" not in by_url
    undated = by_url["https://undated.example/post"]
    assert undated["date_source"] == "unknown" and undated["recency_score"] == UNKNOWN_DATE_RECENCY
    assert by_url["https://www.technologyreview.com/feed-item"]["date_source"] == "feed"
    # Undated items sort last by date
    newest = [i["canonical_url"] for i in get_items(limit=50, query=None, sort="newest") if i.get("found_at")]
    assert newest[-1] == "https://undated.example/post", newest

    # Prospect Watch: a page older than its search date is judged by the page's date
    class DatedFetcher:
        def fetch_text(self, url, snippet):
            return {"text": snippet, "mode": "full", "date": now - timedelta(days=60) if "old" in url else None}

    class SignalLLM:
        def structured(self, prompt, schema, inputs):
            if "is_relevant" in schema.model_fields:
                return {"is_relevant": True, "company": "Beta SA", "signal_type": "expansion", "title": inputs["raw_title"],
                        "summary": "Beta expands.", "evidence": "Beta opens a site", "inferred_need": "ERP",
                        "confidence": 30, "llm_model": "fake/m"}
            return None

    pcfg = cfg.model_copy(deep=True)
    pcfg.prospects.enabled, pcfg.prospects.targets = True, []
    pcfg.prospects.tenders.enabled = False
    pcfg.prospects.countries, pcfg.prospects.industries = ["BE"], ["Retail"]
    prospects = ProspectPipeline(pcfg, db_path=test_db, llm=SignalLLM(), fetcher=DatedFetcher())
    prospects.search_news = lambda query, region: [
        {"url": "https://news.example/beta-old", "title": "Beta expands (re-indexed)", "snippet": "...",
         "source_name": "News", "published_at": now},
        {"url": "https://news.example/beta-new", "title": "Beta expands again", "snippet": "...",
         "source_name": "News", "published_at": now - timedelta(days=2)},
    ]
    assert prospects.run_pipeline(triggered_by="test")["items_ingested"] == 1
    from aidwatch.db import delete_company, get_signals
    signal = get_signals(company_key="beta")[0]
    assert signal["source_url"].endswith("beta-new") and signal["date_source"] == "search"
    delete_company("beta")
    # Each source keeps articles up to its own max age: 7 days by default, here 10 for the first source
    assert ncfg.max_age_days == 7 and ncfg.sources.rss[0].max_age_days is None
    longer = ncfg.model_copy(deep=True)
    longer.sources.rss = longer.sources.rss[:1]
    longer.sources.rss[0].max_age_days = 10
    longer.sources.search_queries = []
    saved = ingest.extract_article
    try:
        ingest.extract_article = lambda url, fallback_snippet="": ("Old text " * 20, None)
        again = ingest.IngestionPipeline(longer, db_path=test_db, llm=FakeLLM())
        again.fetch_rss_items = fake_rss
        assert again.run_pipeline(triggered_by="test")["items_ingested"] == 1   # the 9-day-old article
    finally:
        ingest.extract_article = saved
    from aidwatch.config import tier_label
    assert tier_label("tier_1") == "Primary" and tier_label("tier_9") == "Tier 9"

    print("✔ Dates and sources verified (article date wins, publishers credited, caps, taxonomy, failures logged).")


def test_proposal_usefulness(cfg, test_db):
    """Batch 3: the analysis says why a signal matters and to whom; signals, filtered views and briefs can be shared."""
    import json
    from fastapi.testclient import TestClient
    from aidwatch import ingest, main, topic_brief
    from aidwatch.db import get_item_by_id, get_item_stats, get_items, insert_item, set_item_review
    from aidwatch.llm.base import CONTENT_TYPES, ItemAnalysisOutput, normalize
    from aidwatch.share import citation

    now = datetime.now(timezone.utc).replace(microsecond=0)

    # The new fields are optional for the model, and cleaned
    bare = ItemAnalysisOutput(title="T", summary="S", theme="Other", industry="Technology",
                              relevance_score=50, relevance_rationale="R")
    assert normalize(bare)["entities"] == [] and normalize(bare)["client_implication"] == ""
    full = normalize(ItemAnalysisOutput(
        title="T", summary="S", theme="Other", industry="Technology", relevance_score=90, relevance_rationale="R",
        client_implication="  Banks must   map AI uses. ", eminence_angle="A view.", content_type="Regulation & Guidance",
        entities=["ECB", " ecb ", "", "AI Act.", "x" * 80] + [f"Org {i}" for i in range(10)],
    ))
    assert full["client_implication"] == "Banks must map AI uses."
    assert full["entities"][:2] == ["ECB", "AI Act"] and len(full["entities"]) == 8

    # A run stores them; a content type outside the list goes to "Other"
    class FakeLLM:
        def analyze_item(self, raw_title, **kwargs):
            return {"title": raw_title, "summary": "The ECB set AI expectations for banks.", "theme": "Other",
                    "industry": "Financial Services", "relevance_score": 90, "relevance_rationale": "Supervisory AI rules.",
                    "client_implication": "Banks should inventory their AI models.", "eminence_angle": "Supervisors lead.",
                    "content_type": "Speech", "entities": ["ECB", "AI Act"], "llm_model": "fake/m"}

    rcfg = cfg.model_copy(deep=True)
    rcfg.sources.rss, rcfg.sources.search_queries = rcfg.sources.rss[:1], []
    saved_extract = ingest.extract_article
    try:
        ingest.extract_article = lambda url, fallback_snippet="": ("Body " * 30, now - timedelta(hours=2))
        pipeline = ingest.IngestionPipeline(rcfg, db_path=test_db, llm=FakeLLM())
        pipeline.llm.analyze_item = lambda raw_title, **kw: FakeLLM().analyze_item(raw_title, **kw)
        pipeline.fetch_rss_items = lambda name, url, tier: [
            {"source_name": "Supervisor", "tier": tier, "url": "https://supervisor.example/ai-expectations",
             "title": "Supervisor sets AI expectations", "snippet": "", "listed_at": now, "listed_by": "feed"}]
        assert pipeline.run_pipeline(triggered_by="test")["items_ingested"] == 1
    finally:
        ingest.extract_article = saved_extract
    stored = get_items(query="expectations", limit=5)[0]
    assert stored["relevance_rationale"] == "Supervisory AI rules." and stored["content_type"] == "Other" in CONTENT_TYPES
    assert json.loads(stored["entities"]) == ["ECB", "AI Act"]
    assert stored["client_implication"] == "Banks should inventory their AI models."

    # A citation to paste into a proposal
    when = f"{datetime.fromisoformat(stored['published_at']).astimezone().day}"
    assert citation(stored).startswith("Supervisor sets AI expectations. Supervisor, " + when)
    assert citation(stored).endswith("https://supervisor.example/ai-expectations")
    assert "date unknown" in citation({**stored, "date_source": "unknown"})

    client = TestClient(main.app, base_url="http://testserver")
    same_site = {"origin": "http://testserver"}

    # Each signal has its own page, with the analysis and the share buttons; a rejected one is gone for visitors
    page = client.get(f"/signal/{stored['id']}")
    assert page.status_code == 200
    for text in ("Supervisory AI rules.", "Banks should inventory", "Supervisors lead.", "Copy citation", "Copy link",
                 'data-copy="http://testserver/signal/', "/feed?query=AI+Act&amp;period=all"):
        assert text in page.text, text
    modal = client.get(f"/items/{stored['id']}").text
    assert "Open page" in modal and f'href="/signal/{stored["id"]}"' in modal and "onclick" not in modal
    assert client.get("/signal/999999").status_code == 404

    # Filters live in the address: the list says where it is, and the page opens with the same filters
    listed = client.get("/items", params={"query": "expectations", "period": "all", "theme": "all", "min_score": "0"})
    assert listed.headers["hx-push-url"] == "/feed?query=expectations&period=all"
    assert client.get("/items").headers["hx-push-url"] == "/feed"
    shared = client.get("/feed", params={"query": "expectations", "period": "all", "sort": "newest"}).text
    assert 'value="expectations"' in shared and '<option value="all" selected>' in shared
    assert '<option value="newest" selected>' in shared and "Supervisor sets AI expectations" in shared
    assert "input delay:300ms from:#search-input" in shared, "typing, pasting or clearing the search filters"
    # Feed cards show why the signal is relevant instead of score bars
    assert "Supervisory AI rules." in listed.text and "signal-bar" not in listed.text

    # More than a page: "Load more" fetches the next one, and the header counts the whole filter
    day = now - timedelta(hours=1)
    base = {**stored, "found_via": None}
    for field in ("id", "review_status", "reviewed_at", "ai_theme", "ai_industry", "stats"):
        base.pop(field, None)
    for i in range(55):
        insert_item({**base, "canonical_url": f"https://bulk.example/{i}", "title": f"Zephyrquant update {i}",
                     "published_at": day.isoformat(), "total_score": 50 + (i % 40)}, test_db)
    assert get_item_stats(query="Zephyrquant")["total"] == 55
    first = client.get("/items", params={"query": "Zephyrquant", "period": "all", "sort": "newest"}).text
    assert first.count("Zephyrquant update") == 50 and ">55</span> signals" in first
    assert "Load more" in first and "offset=50" in first
    more = client.get("/items", params={"query": "Zephyrquant", "period": "all", "sort": "newest", "offset": 50})
    assert more.text.count("Zephyrquant update") == 5 and "Load more" not in more.text and "signals" not in more.text
    assert "hx-push-url" not in more.headers
    # Same day as the end of the first page: no repeated day heading
    assert 'data-lucide="calendar"' not in more.text and 'data-lucide="calendar"' in first

    # Topic briefs: every key fact keeps a source, foreign citations are dropped
    class BriefLLM:
        def __init__(self, answer):
            self.answer, self.calls = answer, 0

        def structured(self, prompt, schema, inputs):
            self.calls += 1
            self.inputs = inputs
            return self.answer

    answer = {"title": "Zephyrquant moves", "summary": "Zephyrquant shipped updates [1] and more [99].",
              "key_facts": ["- Update 1 shipped [1]", "An uncited claim", "Bad number [42]", "• Two sources [2][3]"],
              "talking_points": ["1. Clients should watch this [2]", "Plan a review"], "llm_model": "fake/brief"}
    from aidwatch.web.routes.feed import describe_filters, feed_filters, item_filters
    filters = feed_filters(query="Zephyrquant", period="all")
    llm = BriefLLM(answer)
    out = topic_brief.generate_brief(filters, item_filters(filters), describe_filters(filters), llm=llm, config=cfg)
    brief = out["brief"]
    assert "[1]" in llm.inputs["signals"] and "For clients: Banks should inventory" in llm.inputs["signals"]
    assert json.loads(brief["facts_json"]) == ["Update 1 shipped [1]", "Two sources [2][3]"]
    assert json.loads(brief["points_json"]) == ["Clients should watch this [2]", "Plan a review"]
    assert "[99]" not in brief["summary"] and brief["label"] == "“Zephyrquant” · All time"
    # At most PER_SOURCE signals from one source
    assert len(json.loads(brief["sources_json"])) == topic_brief.PER_SOURCE
    # The same filters over the same signals reuse the stored brief; an admin can rewrite it
    again = topic_brief.generate_brief(filters, item_filters(filters), "x", llm=llm, config=cfg)
    assert again["brief"]["id"] == brief["id"] and again.get("reused") and llm.calls == 1
    rewritten = topic_brief.generate_brief(filters, item_filters(filters), "x", created_by="admin", rewrite=True,
                                           llm=llm, config=cfg)
    assert rewritten["brief"]["id"] != brief["id"] and llm.calls == 2
    # Nothing shown, or nothing usable from the model: no brief
    nothing = feed_filters(query="nonexistentwordxyz", period="all")
    assert topic_brief.generate_brief(nothing, item_filters(nothing), "x", llm=llm, config=cfg) == {"error": "empty"}
    other = feed_filters(query="Zephyrquant", period="7d")
    failed = topic_brief.generate_brief(other, item_filters(other), "x", llm=BriefLLM(None), config=cfg)
    assert failed == {"error": "failed"}
    # Visitors share an hourly limit of new briefs; admins do not
    saved_limit = topic_brief.VISITOR_BRIEFS_PER_HOUR
    try:
        topic_brief.VISITOR_BRIEFS_PER_HOUR = 1
        assert topic_brief.generate_brief(other, item_filters(other), "x", llm=llm, config=cfg) == {"error": "limit"}
        assert "brief" in topic_brief.generate_brief(other, item_filters(other), "x", created_by="admin", llm=llm, config=cfg)
    finally:
        topic_brief.VISITOR_BRIEFS_PER_HOUR = saved_limit

    # Shown with linked citations, exported as Markdown with numbered citations
    shown = topic_brief.render_brief(brief)
    assert 'class="cite"' in str(shown["summary_html"]) and 'class="cite"' in str(shown["facts"][0])
    md = shown["markdown"]
    assert md.startswith("# Zephyrquant moves") and "## Key facts" in md and "## Talking points" in md
    first_source = shown["sources"][0]
    assert f"1. {citation(first_source)}" in md and shown["removed_count"] == 0
    # A cited signal rejected since is flagged
    set_item_review(first_source["id"], "rejected")
    assert topic_brief.render_brief(brief)["removed_count"] == 1
    set_item_review(first_source["id"], "pending")
    # Untrusted model text is escaped
    evil = topic_brief.render_brief({**brief, "summary": "<script>x</script> [1]"})
    assert "<script>" not in str(evil["summary_html"])

    # Through the web app: the Brief button posts the feed's filters and opens the brief
    saved_client = topic_brief.LLMClient
    try:
        topic_brief.LLMClient = lambda **kw: BriefLLM({**answer, "title": "Web brief"})
        made = client.post("/briefs", data={"query": "Zephyrquant", "period": "7d", "theme": "all", "min_score": "50"},
                           headers=same_site, follow_redirects=False)
        assert made.status_code == 303 and made.headers["location"].startswith("/briefs/"), made.headers
        page = client.get(made.headers["location"]).text
        for text in ("Web brief", "Key facts", "Talking points", "Download .md", "Copy text", "Back to these signals",
                     'href="/feed?query=Zephyrquant&amp;period=7d&amp;min_score=50"', 'id="source-1"'):
            assert text in page, text
        export = client.get(made.headers["location"] + "/export.md")
        assert export.headers["content-disposition"].startswith('attachment; filename="brief-')
        assert export.text.startswith("# Web brief")
        # Nothing to brief: back to the same feed view, which says why
        empty = client.post("/briefs", data={"query": "nonexistentwordxyz", "period": "all"}, headers=same_site,
                            follow_redirects=False)
        assert empty.headers["location"] == "/feed?query=nonexistentwordxyz&period=all&brief_error=empty"
        assert "no signal matches these filters" in client.get(empty.headers["location"]).text
        assert client.post("/briefs", data={"query": "x"}, headers={"origin": "https://evil.example"}).status_code == 403
        assert client.get("/briefs/999999").status_code == 404
    finally:
        topic_brief.LLMClient = saved_client
    print("✔ Proposal usefulness verified (analysis stored and shown, permalinks, citations, URL filters, paging, briefs).")


def test_prospect_followup(cfg, test_db):
    """Prospects batch: drafts are updated, the team follows companies up, tenders come in as signals."""
    import csv
    import io
    import json
    import urllib.error
    from fastapi.testclient import TestClient
    from aidwatch import main, net, prospects as prospects_mod, tenders
    from aidwatch.config import parse_cpv, parse_language_keywords, format_language_keywords
    from aidwatch.db import (
        delete_company, get_company_followup, get_proposals, get_prospects, get_signals, set_company_followup,
    )
    from aidwatch.prospects import ProspectPipeline, exclusion_matcher, region_language

    now = datetime.now(timezone.utc).replace(microsecond=0)

    # Settings formats
    assert parse_language_keywords("FR | rachat OR levée\n\nbad line\nde | Übernahme") == {"fr": "rachat OR levée", "de": "Übernahme"}
    assert parse_language_keywords(format_language_keywords({"nl": "overname"})) == {"nl": "overname"}
    assert parse_cpv("72000000-5, 79400000 7230000 abc 72000000") == ["72000000", "79400000"]

    # Keywords in the language of each country's news
    assert region_language("be-fr") == "fr" and region_language("uk-en") == "en"
    pcfg = cfg.model_copy(deep=True)
    pcfg.prospects.enabled = True
    pcfg.prospects.targets = []
    pcfg.prospects.countries, pcfg.prospects.industries = ["LU", "DE", "GB"], ["Banking"]
    pcfg.prospects.tenders.enabled = False
    pcfg.prospects.exclude = ["Rivalco", "webinar"]
    pcfg.prospects.min_confidence = 50
    queries = {q["country"]: q["query"] for q in ProspectPipeline(pcfg, db_path=test_db, llm=object()).build_queries()}
    assert "levée de fonds" in queries["LU"] and "Übernahme" in queries["DE"]
    assert pcfg.prospects.signal_keywords in queries["GB"]

    # Exclusions match whole words only
    match = exclusion_matcher(["Rivalco", "AI"])
    assert match("Rivalco wins a bank") and match("New ai lab") and not match("Rivalcorp news") and not match("Said")

    class FakeLLM:
        def __init__(self):
            self.signal_titles, self.proposals = [], 0

        def structured(self, prompt, schema, inputs):
            if schema.__name__ == "SignalOutput":
                self.signal_titles.append(inputs["raw_title"])
                company = "Rivalco SA" if "rival firm" in inputs["raw_title"] else "Lux Bank SA"
                return {"is_relevant": True, "company": company, "signal_type": "expansion",
                        "title": inputs["raw_title"], "summary": "Expands.", "evidence": "opens", "inferred_need": "Data",
                        "confidence": 80, "llm_model": "fake/m"}
            self.proposals += 1
            return {"title": f"Proposal v{self.proposals}", "need": "Data platform [1]", "project": "Build it [2]",
                    "why_now": "Expansion [1] and tender [9]", "scope": "3 months", "contact_angle": "Expansion",
                    "matched_offer": "Data platform", "confidence": 70, "llm_model": "fake/m"}

    class Fetcher:
        def fetch_text(self, url, snippet):
            return {"text": snippet, "mode": "full", "date": None}

    llm = FakeLLM()
    pipeline = ProspectPipeline(pcfg, db_path=test_db, llm=llm, fetcher=Fetcher())
    pipeline.build_queries = lambda: [{"kind": "search", "label": "Banking · Luxembourg", "query": "q", "region": "fr-fr",
                                       "brief": "Banks in Luxembourg", "target": None, "country": "LU", "industry": "Banking"}]
    results = [
        {"url": "https://news.example/luxbank-1", "title": "Lux Bank opens a hub", "snippet": "...", "source_name": "Paperjam",
         "published_at": now},
        {"url": "https://news.example/webinar", "title": "Join our webinar on banking", "snippet": "...",
         "source_name": "Paperjam", "published_at": now},
        {"url": "https://news.example/rival", "title": "A rival firm partners with a bank", "snippet": "...",
         "source_name": "Paperjam", "published_at": now},
    ]
    pipeline.search_news = lambda query, region: list(results)
    assert pipeline.run_pipeline(triggered_by="test")["proposals"] == 1
    # Excluded words never reach the model; an excluded company is not stored
    assert "Join our webinar on banking" not in llm.signal_titles and "A rival firm partners with a bank" in llm.signal_titles
    assert not get_signals(company_key="rivalco")
    first = get_proposals(company_key="lux-bank")
    assert len(first) == 1 and first[0]["title"] == "Proposal v1"

    # A run with a new signal rewrites the open draft instead of adding one; a run with nothing new leaves it alone
    results.append({"url": "https://news.example/luxbank-2", "title": "Lux Bank hires a chief data officer",
                    "snippet": "...", "source_name": "Paperjam", "published_at": now})
    pipeline.run_pipeline(triggered_by="test")
    drafts = get_proposals(company_key="lux-bank")
    assert len(drafts) == 1 and drafts[0]["id"] == first[0]["id"] and drafts[0]["title"] == "Proposal v2"
    assert len(json.loads(drafts[0]["signal_ids"])) == 2 and llm.proposals == 2
    pipeline.run_pipeline(triggered_by="test")
    assert llm.proposals == 2

    # Follow-up: owner, stage, notes; "Not a fit" stops proposals
    set_company_followup("lux-bank", "Camille", "Contacted", "Met the CIO's team", False)
    row = next(p for p in get_prospects() if p["company_key"] == "lux-bank")
    assert (row["owner"], row["stage"], row["not_a_fit"]) == ("Camille", "Contacted", 0)
    assert row["latest_proposal"] == "Proposal v2"
    set_company_followup("lux-bank", "Camille", "Contacted", "Met the CIO's team", True)
    results.append({"url": "https://news.example/luxbank-3", "title": "Lux Bank buys a fintech", "snippet": "...",
                    "source_name": "Paperjam", "published_at": now})
    pipeline.run_pipeline(triggered_by="test")
    assert llm.proposals == 2 and len(get_signals(company_key="lux-bank")) == 3

    # Tenders: tolerant parsing of both APIs
    assert "buyer-country IN (LUX FRA)" in tenders.ted_query(["LU", "FR", "XX"], ["72000000"], now.date())
    assert "classification-cpv IN (72000000)" in tenders.ted_query(["LU"], ["72000000"], now.date())
    assert tenders.boamp_where('données OR "data"', now.date()).endswith('AND ("données" OR "data")')
    ted = tenders.parse_ted({"notices": [
        {"publication-number": "123-2026", "notice-title": {"fra": "Plateforme de données", "eng": "Data platform"},
         "buyer-name": {"fra": ["Ministère des Finances"]}, "buyer-country": ["LUX"],
         "publication-date": "2026-11-18+01:00", "deadline-receipt-tender-date-lot": ["2026-12-20T12:00:00+01:00", "2026-12-15+01:00"],
         "classification-cpv": ["72300000"], "links": {"html": {"ENG": "https://ted.europa.eu/en/notice/-/detail/123-2026"}}},
        {"publication-number": "", "notice-title": "No number"},
    ]})
    assert len(ted) == 1 and ted[0]["title"] == "Data platform" and ted[0]["buyer"] == "Ministère des Finances"
    assert ted[0]["country"] == "LU" and ted[0]["deadline"].date().isoformat() == "2026-12-15"
    assert ted[0]["published_at"].date().isoformat() == "2026-11-18" and ted[0]["url"].endswith("123-2026")
    boamp = tenders.parse_boamp({"results": [
        {"idweb": "26-1234", "objet": "Mise en place d'un entrepôt de données", "nomacheteur": "Ville de Lyon",
         "dateparution": "2026-11-17", "datelimitereponse": "2026-12-10T12:00:00+00:00", "url_avis": None,
         "descripteur_libelle": ["Informatique"], "nature_libelle": "Avis de marché"}]})
    assert boamp[0]["url"] == "https://www.boamp.fr/pages/avis/?q=idweb:26-1234" and boamp[0]["country"] == "FR"
    assert tenders.fetch_tenders("boamp", ["LU"], [], "x", 14, 10) == []   # BOAMP is France only
    assert not tenders.is_open({"deadline": now - timedelta(days=1)}) and tenders.is_open({"deadline": None})

    # An API error keeps the API's own message
    def refuse(*a, **k):
        raise urllib.error.HTTPError("https://api.example/x", 400, "Bad Request", {}, io.BytesIO(b'{"message": "bad field"}'))
    saved_download = net._download
    try:
        net._download = refuse
        try:
            net.fetch_json("https://api.example/x", "ua", payload={"q": 1})
            raise AssertionError("an HTTP error must be raised")
        except RuntimeError as e:
            assert "HTTP 400" in str(e) and "bad field" in str(e)
    finally:
        net._download = saved_download

    # Tenders in a run: an open notice becomes a "tender" signal of its buyer; an expired one is skipped; a failing
    # source is reported
    tcfg = pcfg.model_copy(deep=True)
    tcfg.prospects.tenders.enabled, tcfg.prospects.tenders.sources = True, ["ted", "boamp"]
    tcfg.prospects.countries, tcfg.prospects.industries = ["LU", "FR"], []
    notices = [
        {**ted[0], "deadline": now + timedelta(days=20), "published_at": now - timedelta(days=1)},
        {**ted[0], "url": "https://ted.europa.eu/en/notice/-/detail/999-2026", "title": "Closed one",
         "deadline": now - timedelta(days=1), "published_at": now - timedelta(days=2)},
    ]

    def fake_fetch(source, countries, cpv, keywords, lookback_days, limit):
        if source == "boamp":
            raise RuntimeError("HTTP 503 from boamp")
        return notices

    class TenderLLM(FakeLLM):
        def structured(self, prompt, schema, inputs):
            if schema.__name__ == "SignalOutput":
                self.signal_titles.append(inputs["raw_title"])
                return {"is_relevant": True, "company": "Some other name", "signal_type": "other",
                        "title": inputs["raw_title"], "summary": "A data platform tender.", "evidence": "données",
                        "inferred_need": "Data platform", "confidence": 85, "llm_model": "fake/m"}
            return super().structured(prompt, schema, inputs)

    saved_fetch = prospects_mod.fetch_tenders
    try:
        prospects_mod.fetch_tenders = fake_fetch
        tllm = TenderLLM()
        tpipe = ProspectPipeline(tcfg, db_path=test_db, llm=tllm, fetcher=Fetcher())
        tpipe.build_queries = lambda: []
        outcome = tpipe.run_pipeline(triggered_by="test")
    finally:
        prospects_mod.fetch_tenders = saved_fetch
    assert outcome["errors_count"] == 1 and outcome["items_ingested"] == 1 and tllm.signal_titles == ["Data platform"]
    tender = get_signals(company_key="ministere-des-finances")[0]
    assert tender["signal_type"] == "tender" and tender["company"] == "Ministère des Finances"
    assert tender["industry"] == "Public sector" and tender["fetch_mode"] == "notice" and tender["deadline"]
    assert len(get_proposals(company_key="ministere-des-finances")) == 1

    # Through the web app (admin)
    saved_env = {k: os.environ.get(k) for k in ("ADMIN_USERNAME", "ADMIN_PASSWORD")}
    os.environ.update(ADMIN_USERNAME="admin", ADMIN_PASSWORD="prospects-test-passphrase")
    try:
        client = TestClient(main.app, base_url="http://testserver")
        same_site = {"origin": "http://testserver"}
        assert client.get("/prospects.csv").status_code == 403
        assert client.post("/login", data={"username": "admin", "password": "prospects-test-passphrase"},
                           headers=same_site, follow_redirects=False).status_code == 303

        # Not a fit: hidden by default, shown with its filter
        page = client.get("/prospects").text
        assert "Ministère des Finances" in page and "/prospects/company/lux-bank" not in page
        assert "/prospects/company/lux-bank" in client.get("/prospects", params={"stage": "not_a_fit"}).text
        # Open tenders, with their deadline
        assert "Open tenders" in page and "Deadline" in page and "in 20 days" in page
        # Proposal citations link to the cited signals; a number with no signal is dropped
        assert 'class="cite" data-n="1" href="https://ted.europa.eu/en/notice/-/detail/123-2026"' in page
        assert "[9]" not in page and "Sources (1)" in page

        # Follow-up saved from the company page
        detail = client.get("/prospects/company/ministere-des-finances").text
        assert "Follow-up" in detail and "Deadline" in detail
        saved = client.post("/prospects/company/ministere-des-finances/followup", headers=same_site,
                            data={"owner": "  Sam  ", "stage": "Qualified", "notes": "=HYPERLINK(\"x\")"})
        assert saved.status_code == 200 and "Saved" in saved.text and 'value="Sam"' in saved.text
        assert get_company_followup("ministere-des-finances")["stage"] == "Qualified"
        assert client.post("/prospects/company/unknown-co/followup", headers=same_site, data={}).status_code == 404
        assert "Qualified" in client.get("/prospects", params={"stage": "Qualified"}).text

        # A company name is text, never script: the erase confirmation is a data attribute that app.js reads, so a
        # quote in the name can neither break it (and erase without asking) nor run code
        from aidwatch.db import insert_signal
        insert_signal({"company_key": "quote-co", "company": "Maison d'Exemple \"Data\" ');alert(1);('", "signal_type": "news",
                       "title": "Quote test", "summary": "Quote test.", "confidence": 80,
                       "source_url": "https://example.com/quote-co", "created_at": now.isoformat()})
        quoted = client.get("/prospects/company/quote-co").text
        assert "onsubmit" not in quoted and "alert(1);('?" not in quoted
        assert ('data-confirm="Delete all signals and proposals about Maison d&#39;Exemple &#34;Data&#34; &#39;);alert(1);'
                '(&#39;? This cannot be undone."') in quoted
        delete_company("quote-co")

        # CSV export: the filtered companies with their follow-up; formulas are neutralised
        exported = client.get("/prospects.csv", params={"stage": "Qualified"})
        assert exported.headers["content-disposition"].startswith('attachment; filename="prospects-')
        assert exported.text.startswith("\ufeffCompany,")
        rows = list(csv.reader(io.StringIO(exported.text.lstrip("\ufeff"))))
        assert len(rows) == 2 and rows[1][0] == "Ministère des Finances" and rows[1][8] == "Qualified"
        assert rows[1][9] == "Sam" and rows[1][11] == "'=HYPERLINK(\"x\")"
        assert rows[1][-1] == "http://testserver/prospects/company/ministere-des-finances"

        # Settings: the new fields are shown, and a tender source can be tested from the form
        settings = client.get("/settings").text
        for text in ("prospects_keywords_lang", "prospects_exclude", "tenders_enabled", "tenders_cpv", "/settings/tenders/test"):
            assert text in settings, text
        saved_json = tenders.fetch_json
        try:
            tenders.fetch_json = lambda url, ua, payload=None, **k: {"notices": [
                {"publication-number": "5-2026", "notice-title": "Data analytics services", "buyer-name": "City",
                 "publication-date": now.strftime("%Y-%m-%d")}]}
            tested = client.post("/settings/tenders/test", headers=same_site,
                                 data={"source": "ted", "prospects_countries": "LU", "tenders_cpv": "72000000"})
            assert tested.status_code == 200 and "Tenders OK: 1 notice" in tested.text and "Data analytics services" in tested.text
        finally:
            tenders.fetch_json = saved_json
        assert client.post("/settings/tenders/test", headers=same_site, data={"source": "x"}).status_code == 400
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value

    # Settings form round trip for the new fields
    from starlette.datastructures import FormData
    from aidwatch.web.routes.settings import config_from_form
    form = FormData([("schedule_time", "07:00"), ("prospects_keywords_lang", "fr | rachat"), ("prospects_exclude", "Rivalco\n"),
                     ("tenders_enabled", "1"), ("tenders_sources[]", "ted"), ("tenders_sources[]", "evil"),
                     ("tenders_cpv", "72000000"), ("tenders_keywords", "données"), ("tenders_max_results", "15")])
    built = config_from_form(form).prospects
    assert built.keywords_by_language == {"fr": "rachat"} and built.exclude == ["Rivalco"]
    assert built.tenders.enabled and built.tenders.sources == ["ted"] and built.tenders.max_results == 15

    # Erasure covers the follow-up
    delete_company("ministere-des-finances")
    delete_company("lux-bank")
    assert get_company_followup("lux-bank") is None and not get_proposals(company_key="lux-bank")
    print("✔ Prospects verified (one open draft, follow-up, not a fit, CSV, citations, languages, exclusions, tenders).")


def test_stories(cfg, test_db):
    """The same news from several sources is grouped into one story, shown and counted once."""
    import json
    from fastapi.testclient import TestClient
    from aidwatch import ingest, main, stories
    from aidwatch.db import (get_item_by_id, get_item_stats, get_items, get_story_members, insert_item, set_item_review,
                             set_story)
    from aidwatch.web.routes.review import parse_signal_ref

    now = datetime.now(timezone.utc)

    def item(slug, title, entities, tier=60.0, score=70.0, when=now, summary="Summary."):
        data = {
            "canonical_url": f"https://{slug}.example/story", "title": title, "source_name": slug.title(),
            "published_at": when.isoformat(), "ingested_date": when.strftime("%Y-%m-%d"), "summary": summary,
            "theme": "Other", "industry": "Banking", "tier_score": tier, "relevance_score": 70.0, "recency_score": 90.0,
            "total_score": score, "raw_text": "", "created_at": now.isoformat(),
            "score_breakdown_json": '{"tier": {"contribution": 18.0}, "relevance": {"contribution": 35.0}, '
                                    '"recency": {"contribution": 18.0}}',
            "entities": json.dumps(entities),
        }
        return {**data, "id": insert_item(data, test_db), "story_id": None}

    # Matching without AI: accents and case do not matter; titles share most words, or two organisations
    assert stories.fold("Société Générale") == "societe generale"
    assert stories.title_words("The Bank's new AI plan for 2026") == {"bank", "plan", "2026"}
    deal = item("ledger", "Quillbank signs AI deal with Vornix", ["Quillbank", "Vornix"], tier=100.0, score=70.0,
                summary="Quillbank and Vornix sign a deal.")
    accord = item("gazette", "Quillbank signe un accord avec Vornix", ["QUILLBANK", "Vornix"], score=85.0)
    other = item("wire", "Quillbank opens a data centre with Vornix chips", ["Quillbank", "Vornix"], score=60.0)
    alone = item("daily", "Central banks discuss stablecoins", ["ECB"], score=65.0)
    stale = item("archive", "Quillbank signs AI deal with Vornix", ["Quillbank", "Vornix"], when=now - timedelta(days=12))
    assert stories.match_strength(accord, deal) > 0           # same story in two languages, by organisations
    assert stories.match_strength(alone, deal) == 0
    assert stories.match_strength(stale, deal) == 0           # published too far apart

    class StoryLLM:
        """Says two articles are the same story only for the Quillbank deal, in English and French."""
        def __init__(self):
            self.calls = 0

        def structured(self, prompt, schema, inputs):
            self.calls += 1
            titles = {inputs["a_title"], inputs["b_title"]}
            return {"same_story": titles == {deal["title"], accord["title"]}}

        def analyze_item(self, **kwargs):
            return None

    llm = StoryLLM()
    # The first signal of a story has nothing to join; the French article joins it; the other Quillbank news,
    # shortlisted on the same organisations, is kept apart by the AI check
    assert stories.group_item(deal, llm, pool=[]) is None
    story = stories.group_item(accord, llm)
    assert story and get_item_by_id(deal["id"])["story_id"] == story == get_item_by_id(accord["id"])["story_id"]
    assert stories.group_item(other, llm) is None and get_item_by_id(other["id"])["story_id"] is None
    assert stories.group_item(alone, llm) is None
    assert llm.calls <= 1 + 2 * stories.MAX_CHECKS
    # No answer from the AI never groups
    class SilentLLM:
        def structured(self, prompt, schema, inputs):
            return None
    assert stories.group_item({**accord, "id": other["id"], "story_id": None}, SilentLLM(), pool=[deal]) is None

    # The feed shows the story once, as its lead (best tier first), with the other source listed
    shown = get_items(query="Quillbank", hide_rejected=True, one_per_story=True, limit=50)
    ids = [i["id"] for i in shown]
    assert deal["id"] in ids and accord["id"] not in ids and other["id"] in ids, ids
    assert len(get_items(query="Quillbank", hide_rejected=True, limit=50)) == len(ids) + 1
    assert get_item_stats(query="Quillbank", hide_rejected=True, one_per_story=True)["total"] == len(ids)
    lead = stories.attach_coverage([get_item_by_id(deal["id"])])[0]
    assert [m["id"] for m in lead["coverage"]] == [accord["id"]]
    # A rejected lead hands over to the next signal of the story; visitors no longer see it in the coverage
    set_item_review(deal["id"], "rejected", "duplicate")
    shown = [i["id"] for i in get_items(query="Quillbank", hide_rejected=True, one_per_story=True, limit=50)]
    assert accord["id"] in shown and deal["id"] not in shown
    assert stories.attach_coverage([get_item_by_id(accord["id"])])[0]["coverage"] == []
    assert len(stories.attach_coverage([get_item_by_id(accord["id"])], include_rejected=True)[0]["coverage"]) == 1
    set_item_review(deal["id"], "pending")
    # Briefs and new newsletter issues count a story once
    assert [i["id"] for i in stories.one_per_story([get_item_by_id(accord["id"]), get_item_by_id(deal["id"]), alone])] \
        == [deal["id"], alone["id"]]

    # Admins fix mistakes: merge a missed duplicate, split a wrong one; a story left with one signal dissolves
    assert stories.merge(alone["id"], deal["id"]) == story
    assert {m["id"] for m in get_story_members([story])} == {deal["id"], accord["id"], alone["id"]}
    stories.split(alone["id"])
    stories.split(accord["id"])
    assert get_item_by_id(deal["id"])["story_id"] is None and get_item_by_id(accord["id"])["story_id"] is None
    assert parse_signal_ref("42") == 42 and parse_signal_ref("https://watch.example/signal/42/") == 42
    assert parse_signal_ref("signal 4x") is None

    # A run groups what it stores; older signals are grouped once by the backfill
    pipeline = ingest.IngestionPipeline(cfg, db_path=test_db, llm=llm)
    assert pipeline._group_story(get_item_by_id(accord["id"])) is True
    set_story([deal["id"], accord["id"]], None)
    assert stories.group_existing(llm) == 1
    assert get_item_by_id(accord["id"])["story_id"] == get_item_by_id(deal["id"])["story_id"] is not None
    # A model that fails does not stop the run
    class BrokenLLM:
        def structured(self, prompt, schema, inputs):
            raise RuntimeError("model down")
    assert ingest.IngestionPipeline(cfg, db_path=test_db, llm=BrokenLLM())._group_story(dict(other)) is False

    # In the app: the card says how many sources covered it, the detail lists them; admins merge and split
    client = TestClient(main.app, base_url="http://testserver")
    same_site = {"origin": "http://testserver"}
    cards = client.get("/items", params={"query": "Quillbank", "period": "all"}).text
    assert "Covered by 2 sources" in cards and "Also covered by Gazette" in cards
    assert accord["title"] not in cards
    detail = client.get(f"/signal/{deal['id']}").text
    assert "Also covered by" in detail and f'href="/signal/{accord["id"]}"' in detail and "/story/merge" not in detail
    assert client.post(f"/items/{deal['id']}/story/split", data={"member": accord["id"]}, headers=same_site).status_code == 403
    saved_env = {k: os.environ.get(k) for k in ("ADMIN_USERNAME", "ADMIN_PASSWORD")}
    os.environ.update(ADMIN_USERNAME="admin", ADMIN_PASSWORD="stories-test-passphrase")
    try:
        assert client.post("/login", data={"username": "admin", "password": "stories-test-passphrase"},
                           headers=same_site, follow_redirects=False).status_code == 303
        assert "/story/merge" in client.get(f"/signal/{deal['id']}").text
        merged = client.post(f"/items/{deal['id']}/story/merge", data={"into": f"http://testserver/signal/{other['id']}"},
                             headers=same_site)
        assert merged.status_code == 200 and merged.headers["hx-trigger"] == "review-changed"
        assert get_item_by_id(deal["id"])["story_id"] == get_item_by_id(other["id"])["story_id"] is not None
        assert "Wire" in merged.text
        assert "No other signal" in client.post(f"/items/{deal['id']}/story/merge", data={"into": "999999"},
                                                headers=same_site).text
        split_out = client.post(f"/items/{deal['id']}/story/split", data={"member": other["id"]}, headers=same_site)
        assert split_out.status_code == 200 and get_item_by_id(other["id"])["story_id"] is None
        assert "Also covered by" not in split_out.text and "/story/merge" in split_out.text
        # Moving the lead out left the French article alone: its story dissolved
        assert get_item_by_id(accord["id"])["story_id"] is None
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Stories verified (matching, AI check, one lead per story, coverage, merge and split, backfill).")



def test_settings_cleanup():
    """Max age per source, output language, readable tiers, the schedule's time zone."""
    from starlette.datastructures import FormData
    from aidwatch.llm import LLMClient
    from aidwatch.llm.base import language_note
    from aidwatch.scheduler import schedule_timezone
    from aidwatch.web.routes.settings import config_from_form

    form = FormData([("schedule_time", "07:00"), ("max_age_days", "10"), ("output_language", "French"),
                     ("rss_name[]", "CSSF"), ("rss_url[]", "https://cssf.example/feed"), ("rss_tier[]", "tier_1"),
                     ("rss_max_age[]", "30"),
                     ("rss_name[]", "Blog"), ("rss_url[]", "https://blog.example/feed"), ("rss_tier[]", "tier_3"),
                     ("rss_max_age[]", ""),
                     ("query_name[]", "Q"), ("query_string[]", "AI Act"), ("query_tier[]", "tier_3"),
                     ("query_max[]", "5"), ("query_max_age[]", "3")])
    built = config_from_form(form)
    assert built.max_age_days == 10 and built.output_language == "French"
    assert [r.max_age_days for r in built.sources.rss] == [30, None]
    assert built.sources.search_queries[0].max_age_days == 3
    assert config_from_form(FormData([("schedule_time", "07:00"), ("output_language", "Klingon")])).output_language == "English"
    assert config_from_form(FormData([("schedule_time", "07:00")])).max_age_days == 7

    # The chosen language reaches every prompt through its reminder; English adds nothing
    class Capture:
        name = "fake"

        def is_configured(self):
            return True

        def analyze(self, inputs, **task):
            self.inputs = inputs
            return {"ok": True}

    provider = Capture()
    LLMClient([provider], output_language="German").structured(None, None, {"x": "1"})
    assert "in German" in provider.inputs["reminder"] and "exactly as listed" in provider.inputs["reminder"]
    LLMClient([provider]).analyze_item("T", "body", "S", "profile", ["A"], ["B"])
    assert provider.inputs["reminder"] == "" and language_note("English") == ""

    tz = schedule_timezone()
    assert tz
    saved = os.environ.get("SCHEDULE_TIMEZONE")
    os.environ["SCHEDULE_TIMEZONE"] = "Europe/Luxembourg"
    try:
        assert schedule_timezone() == "Europe/Luxembourg"
    finally:
        os.environ.pop("SCHEDULE_TIMEZONE")
        if saved is not None:
            os.environ["SCHEDULE_TIMEZONE"] = saved

    # The Settings page shows them
    from fastapi.testclient import TestClient
    from aidwatch import main
    saved_env = {k: os.environ.get(k) for k in ("SESSION_SECRET", "ADMIN_PASSWORD")}
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="a-much-longer-passphrase")
    try:
        client = TestClient(main.app, base_url="http://testserver")
        same_site = {"origin": "http://testserver"}
        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"}, headers=same_site)
        page = client.get("/settings").text
        for text in ("Default max article age (days)", "Freshness window (hours)", 'name="rss_max_age[]"',
                     'name="query_max_age[]"', "Language the AI writes in", f"24-hour time, {tz}", ">Primary<",
                     "Reputable media and firms"):
            assert text in page, text
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Settings cleanup verified (max age per source, output language, tier names, time zone).")




def test_navigation():
    """Header pills with icon + text, side menu, phone bottom bar with a "More" list, shared Review badge."""
    import re
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.web.templating import templates

    def links(html, start, end):
        part = html[html.index(start):]
        part = part[:part.index(end)]
        return re.findall(r'<a href="([^"]+)"', part)

    saved_env = {k: os.environ.get(k) for k in ("SESSION_SECRET", "ADMIN_PASSWORD")}
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="a-much-longer-passphrase")
    try:
        client = TestClient(main.app, base_url="http://testserver")
        visitor = client.get("/feed").text
        # Visitors: News Watch's two public pages, which always fit; no "More"
        assert links(visitor, "data-nav-inline", "</nav>") == ["/overview", "/feed"]
        assert links(visitor, 'class="bottom-nav', "</nav>") == ["/overview", "/feed"]
        assert 'id="nav-more"' not in visitor and "/logout" not in visitor
        assert 'data-lucide="newspaper" class="w-4 h-4 shrink-0"></i><span class="nav-pill-text">Feed</span>' in visitor
        assert '<body class="min-h-full' in visitor, "a body as tall as the window takes the sticky header away"

        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"},
                    headers={"origin": "http://testserver"})
        page = client.get("/runs").text
        every = ["/overview", "/feed", "/review", "/newsletters", "/runs", "/settings"]   # News Watch's pages
        assert links(page, "data-nav-inline", "</nav>") == every
        assert links(page, 'id="nav-drawer"', "</nav>") == every
        # Phone: four pages and "More", which holds the rest and Log out, and shows as current on Runs
        assert links(page, 'class="bottom-nav', "</nav>") == every[:4]
        assert links(page, 'id="nav-more"', "</nav>") == every[4:]
        assert 'action="/logout"' in page[page.index('id="nav-more"'):]
        assert re.search(r'popovertarget="nav-more" class="pill bottom-nav-item text-fg"', page)
        assert page.count('aria-current="page"') == 3  # header pill, side menu, "More" list
        # ...and the "More" slot shows Runs itself, with a chevron so it still reads as a menu
        more_btn = page[page.index('popovertarget="nav-more" class'):]
        more_btn = more_btn[:more_btn.index("</button>")]
        assert 'aria-label="More pages, current page Runs"' in more_btn
        assert 'data-lucide="history"' in more_btn and 'data-lucide="chevron-up"' in more_btn
        assert "</span>Runs" in more_btn and ">More<" not in more_btn
        # On a page of the bar itself, the slot is plain "More"
        feed_btn = client.get("/feed").text
        feed_btn = feed_btn[feed_btn.index('popovertarget="nav-more" class'):]
        feed_btn = feed_btn[:feed_btn.index("</button>")]
        assert "text-fg-3" in feed_btn and ">More<" in feed_btn and "chevron-up" not in feed_btn
        assert "nav-review-count" not in page, "nothing waits for approval, so Review has no badge"
        assert "js/nav.js" in page
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Navigation verified (header pills, side menu, bottom bar with More).")


def test_toolbox():
    """The toolbox (item 10 of the 27 Nov meeting): a home page with a tile per tool, a tool switcher next to the
    logo, each tool's own pages in the nav. Prospect Watch is for admins, and only while shown in Settings."""
    import re
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.modules import MODULES, current_module, visible_modules

    assert [m["key"] for m in visible_modules(False, True)] == ["news"], "Prospect Watch is for admins"
    assert [m["key"] for m in visible_modules(True, False)] == ["news"], "hidden for admins too"
    assert [m["key"] for m in visible_modules(True, True)] == ["news", "prospects"]
    assert current_module("feed", None, MODULES)["key"] == "news" and current_module("toolbox", None, MODULES) is None
    assert current_module("settings", None, MODULES)["key"] == "news"
    assert current_module("settings", "prospects", MODULES)["key"] == "prospects"
    assert current_module("settings", "prospects", MODULES[:1])["key"] == "news", "a hidden tool is not taken"

    saved_env = {k: os.environ.get(k) for k in ("SESSION_SECRET", "ADMIN_PASSWORD")}
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="a-much-longer-passphrase")
    try:
        client = TestClient(main.app, base_url="http://testserver")
        # Visitors: News Watch only, no admin bits; the home has no tool nav and no switcher
        home = client.get("/").text
        assert "<title>Toolbox</title>" in home and "AI, Data &amp; Intelligent Automation Toolbox" in home
        assert 'aria-label="Open News Watch"' in home and "Prospect Watch" not in home
        assert "Room for the next tool" not in home and 'href="/settings"' not in home
        assert 'id="tool-switcher"' not in home and 'class="bottom-nav' not in home and "run-button-container" not in home
        assert "signals this week" in home and "last Overview" in home
        moved = client.get("/?id=5", follow_redirects=False)
        assert moved.status_code == 301 and moved.headers["location"] == "/overview?id=5", "old Overview links"
        feed = client.get("/feed").text
        assert "<title>News Watch · Toolbox</title>" in feed and 'id="tool-switcher"' in feed
        assert 'aria-label="Toolbox home"' in feed and 'data-anchor-align="start"' in feed
        menu = feed[feed.index('id="tool-menu"'):]
        menu = menu[:menu.index("</div>\n")]
        assert re.findall(r'<a href="([^"]+)"', menu) == ["/feed", "/"]

        # Admins (Prospect Watch shown in the test config): both tools, Settings, room for the next one
        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"},
                    headers={"origin": "http://testserver"})
        home = client.get("/").text
        assert 'aria-label="Open Prospect Watch"' in home and "From an original idea by Mathis" in home
        assert "companies followed" in home and 'href="/settings"' in home and "Room for the next tool" in home
        assert "joins as a module" not in home, "no explanatory blurbs"
        assert "2 available" in home and "run-button-container" not in home
        page = client.get("/prospects").text
        assert "<title>Prospect Watch · Toolbox</title>" in page and "run-button-container" in page
        nav = page[page.index("data-nav-inline"):]
        nav = nav[:nav.index("</nav>")]
        assert re.findall(r'<a href="([^"]+)"', nav) == ["/prospects", "/settings?tool=prospects#prospect-watch"]
        menu = page[page.index('id="tool-menu"'):]
        assert re.findall(r'<a href="([^"]+)"', menu[:menu.index("</div>\n")]) == ["/feed", "/prospects", "/"]
        # One Settings page, framed by the tool it was opened from
        assert "<title>Prospect Watch · Toolbox</title>" in client.get("/settings?tool=prospects").text
        assert "<title>News Watch · Toolbox</title>" in client.get("/settings").text
        assert "<title>Toolbox</title>" in client.get("/login").text
    finally:
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Toolbox verified (home tiles, tool switcher, each tool's nav, Prospect Watch for admins when shown).")


def test_run_choices():
    """Run now offers news, Prospect Watch or both. A manual choice always runs; the Prospect Watch switch only
    covers the daily scheduled run."""
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from aidwatch import main, scheduler
    from aidwatch.web.routes import runs as runs_routes

    ran = []

    class FakePipeline:
        def __init__(self, name):
            self.name = name

        def run_pipeline(self, triggered_by="manual", progress=None):
            ran.append((self.name, triggered_by))
            return {"status": "SUCCESS", "items_ingested": 0}

    enabled = {"on": False}
    saved = (scheduler.IngestionPipeline, scheduler.ProspectPipeline, scheduler.load_config)
    scheduler.IngestionPipeline = lambda: FakePipeline("news")
    scheduler.ProspectPipeline = lambda config: FakePipeline("prospects")
    scheduler.load_config = lambda: SimpleNamespace(prospects=SimpleNamespace(enabled=enabled["on"]))
    try:
        # Daily run: Prospect Watch only when switched on
        scheduler.run_ingestion_job()
        assert ran == [("news", "scheduled")]
        ran.clear(); enabled["on"] = True
        scheduler.run_ingestion_job()
        assert ran == [("news", "scheduled"), ("prospects", "scheduled")]
        # Manual: each choice runs as asked, even with Prospect Watch switched off
        enabled["on"] = False
        for choice, expected in [("news", ["news"]), ("prospects", ["prospects"]), ("both", ["news", "prospects"])]:
            ran.clear()
            assert scheduler.start_run("manual", scheduler.RUN_CHOICES[choice])
            for _ in range(200):
                if not scheduler._run_lock.locked():
                    break
                time.sleep(0.01)
            assert [name for name, _ in ran] == expected, (choice, ran)
    finally:
        scheduler.IngestionPipeline, scheduler.ProspectPipeline, scheduler.load_config = saved

    # The route passes the menu's choice on, defaults to both, and refuses anything else
    started = []
    saved_start = runs_routes.start_run
    saved_env = {k: os.environ.get(k) for k in ("SESSION_SECRET", "ADMIN_PASSWORD")}
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="a-much-longer-passphrase")
    runs_routes.start_run = lambda triggered_by="manual", jobs=(): started.append(jobs) or True
    try:
        client = TestClient(main.app, base_url="http://testserver")
        same_site = {"origin": "http://testserver"}
        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"}, headers=same_site)
        for choice in ("news", "prospects", "both"):
            assert client.post("/run", data={"jobs": choice}, headers=same_site).status_code == 200
        assert client.post("/run", headers=same_site).status_code == 200
        assert started == [("news",), ("prospects",), ("news", "prospects"), ("news", "prospects")]
        assert client.post("/run", data={"jobs": "everything"}, headers=same_site).status_code == 400
        # The menu sits outside the polled button container, so the 2-second refresh never closes it
        page = client.get("/runs").text
        box = page.index('id="run-button-container"')
        assert page.index('id="run-menu"') > page.index("</div>", box)
        assert 'popovertarget="run-menu"' in page
        assert all(f'name="jobs" value="{v}"' in page for v in ("both", "news", "prospects"))
    finally:
        runs_routes.start_run = saved_start
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Run choices verified (news, Prospect Watch or both; the switch only covers the daily run).")


def test_demo_database():
    """Settings' "Demo database": web requests read and write a copy of demo/demo.db instead of the real database,
    with a notice; runs keep the real one; switching it on again starts from a fresh copy."""
    import shutil
    import tempfile
    from pathlib import Path
    from fastapi.testclient import TestClient
    from starlette.datastructures import FormData
    from aidwatch import db, demo_db, main, scheduler
    from aidwatch.db.sqlite import SQLiteBackend
    from aidwatch.web.routes import settings as settings_routes
    from aidwatch.web.routes.settings import config_from_form

    assert config_from_form(FormData([("schedule_time", "07:00")])).demo_database is False
    assert config_from_form(FormData([("schedule_time", "07:00"), ("demo_database", "1")])).demo_database is True

    work = Path(tempfile.mkdtemp())
    now = datetime.now(timezone.utc)

    def item(url, title):
        return {"canonical_url": url, "title": title, "source_name": "Test", "published_at": now.isoformat(),
                "ingested_date": now.strftime("%Y-%m-%d"), "summary": "Summary.", "theme": "Other",
                "industry": "Other", "tier_score": 70.0, "relevance_score": 80.0, "recency_score": 90.0,
                "total_score": 80.0, "score_breakdown_json": "{}", "raw_text": "", "created_at": now.isoformat()}

    def make(path, url, title):
        backend = SQLiteBackend(str(path))
        db._init_tables(backend)
        backend.insert_item({**db._ITEM_OPTIONAL_FIELDS, **item(url, title)})
        return backend

    real = make(work / "real.db", "https://real.example/a", "Live signal only in the real database")
    make(work / "demo-source.db", "https://demo.example/a", "Sample signal from the demo database")
    saved = (db._backend, demo_db.DEMO_DB_PATH, demo_db._enabled, settings_routes.save_config, settings_routes.reschedule_job)
    saved_env = {k: os.environ.get(k) for k in ("SESSION_SECRET", "ADMIN_PASSWORD", "DEMO_WORKING_PATH")}
    os.environ.update(SESSION_SECRET="s" * 40, ADMIN_PASSWORD="a-much-longer-passphrase",
                      DEMO_WORKING_PATH=str(work / "demo-working.db"))
    db._backend, demo_db.DEMO_DB_PATH = real, work / "demo-source.db"
    settings_routes.save_config = lambda config: None
    settings_routes.reschedule_job = lambda config: None
    db.forget_demo_backend()
    demo_db._enabled = False
    try:
        client = TestClient(main.app, base_url="http://testserver")
        same_site = {"origin": "http://testserver"}
        feed = client.get("/feed?period=all").text
        assert "Live signal only" in feed and "Sample signal" not in feed and "demo-notice" not in feed

        # Switched on from Settings: every page shows the demo, with a notice; the real database is untouched
        client.post("/login", data={"username": "admin", "password": "a-much-longer-passphrase"}, headers=same_site)
        form = {"schedule_time": "07:00", "demo_database": "1"}
        saved_page = client.post("/settings", data=form, headers=same_site).text
        assert "Pages now show the demo database" in saved_page
        assert demo_db.enabled() and (work / "demo-working.db").is_file()
        feed = client.get("/feed?period=all").text
        assert "Sample signal" in feed and "Live signal only" not in feed
        assert 'class="demo-notice"' in feed and "Runs still write to the live database" in feed
        assert 'name="demo_database" value="1"' in client.get("/settings").text   # (config.yaml is not written here)
        visitor = TestClient(main.app, base_url="http://testserver").get("/feed?period=all").text
        assert "Sample signal" in visitor and 'class="demo-notice"' in visitor and "Runs still" not in visitor

        # Changes made during the demo go to the working copy, never to the committed file or the real database
        demo_id = next(i["id"] for i in SQLiteBackend(str(work / "demo-working.db")).get_items(
            None, None, None, None, None, 10, 0, None, None, False, "score", False))
        assert client.post(f"/items/{demo_id}/review", data={"status": "approved"}, headers=same_site).status_code < 500
        status = lambda path: sqlite3.connect(path).execute("select review_status from items").fetchone()[0]
        assert status(str(work / "demo-working.db")) == "approved" and status(str(work / "demo-source.db")) != "approved"
        assert real.get_items(None, None, None, None, None, 10, 0, None, None, False, "score", False)[0]["review_status"] != "approved"

        # Outside a request (a run's thread) the real database is used
        assert db.get_backend() is real
        seen = []
        token = demo_db._in_demo.set(True)
        try:
            saved_run = scheduler._run_locked
            scheduler._run_locked = lambda *a: (seen.append(db.get_backend()), scheduler._finish())
            assert scheduler.start_run("manual", ("news",))
            for _ in range(200):
                if seen:
                    break
                time.sleep(0.01)
        finally:
            scheduler._run_locked = saved_run
            demo_db._in_demo.reset(token)
        assert seen == [real], "a run started from a demo page writes to the real database"

        # Off again: the real database; on again: a fresh copy, so the demo approval is gone
        client.post("/settings", data={"schedule_time": "07:00"}, headers=same_site)
        assert "Live signal only" in client.get("/feed?period=all").text and not demo_db.enabled()
        client.post("/settings", data=form, headers=same_site)
        assert status(str(work / "demo-working.db")) != "approved"

        # No committed file: the switch stays off and says why
        demo_db.set_enabled(False)
        demo_db.DEMO_DB_PATH = work / "missing.db"
        page = client.post("/settings", data=form, headers=same_site).text
        assert "is missing" in page and not demo_db.enabled()
    finally:
        (db._backend, demo_db.DEMO_DB_PATH, demo_db._enabled, settings_routes.save_config,
         settings_routes.reschedule_job) = saved
        db.forget_demo_backend()
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
        shutil.rmtree(work, ignore_errors=True)
    assert demo_db.DEMO_DB_PATH.is_file(), "demo/demo.db is committed"
    conn = sqlite3.connect(str(demo_db.DEMO_DB_PATH))
    assert conn.execute("select count(*) from items").fetchone()[0] > 0
    # The repository is public: its Prospect Watch companies are the fictional ones of demo/prospects.json only,
    # with no link to a real article
    import json
    fictional = {c["company"] for c in json.loads(Path("demo/prospects.json").read_text(encoding="utf-8"))["prospects"]}
    stored = {r[0] for r in conn.execute("select company from prospect_signals union select company from proposals")}
    assert stored == fictional, stored ^ fictional
    assert all(u.startswith("https://example.com/") for (u,) in conn.execute("select source_url from prospect_signals"))
    conn.close()
    print("✔ Demo database verified (pages show the sample data with a notice, runs keep the real database).")


def test_session_secret():
    """setup.cmd writes a random SESSION_SECRET without Node, and keeps a real one."""
    import tempfile
    from aidwatch.session_secret import ensure_session_secret
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, ".env")
        for start in ("A=1\nSESSION_SECRET=change-me\nB=2\n", "A=1\n", "SESSION_SECRET=\n"):
            with open(path, "w") as f:
                f.write(start)
            assert ensure_session_secret(path), start
            text = open(path).read()
            secret = [l for l in text.splitlines() if l.startswith("SESSION_SECRET=")][0].split("=", 1)[1]
            assert len(secret) >= 32, text
            assert not ensure_session_secret(path) and open(path).read() == text, "a real secret is kept"
    print("  session secret OK")


def test_setup_check():
    """setup.cmd's AI check: follows LLM_PROVIDERS, ignores the .env.example placeholder key, needs Ollama to answer
    with a configured model pulled, and never fails the setup."""
    from aidwatch.setup_check import GEMINI_PLACEHOLDER, provider_status

    down = lambda url: None
    def up(*models):
        return lambda url: list(models)

    ready = lambda status: [name for name, ok, _ in status if ok]
    # The copied .env.example: placeholder key, Ollama not installed -> nothing ready
    example = {"GEMINI_API_KEY": GEMINI_PLACEHOLDER, "LLM_PROVIDERS": "gemini,ollama", "OLLAMA_MODELS": "llama3.1:8b"}
    assert ready(provider_status(example, down)) == []
    # Either provider alone is enough
    assert ready(provider_status({**example, "GEMINI_API_KEY": "real-key"}, down)) == ["gemini"]
    assert ready(provider_status(example, up("llama3.1:8b"))) == ["ollama"]
    # Ollama running without the model is not ready, and says what to pull; a bare name matches ":latest"
    (_, ok, note), = [s for s in provider_status(example, up("mistral:latest")) if s[0] == "ollama"]
    assert not ok and "ollama pull llama3.1:8b" in note
    assert ready(provider_status({**example, "OLLAMA_MODELS": "mistral"}, up("mistral:latest"))) == ["ollama"]
    # Only the listed providers, in order; unknown names are reported, not fatal
    assert [s[0] for s in provider_status({**example, "LLM_PROVIDERS": "ollama, bogus"}, down)] == ["ollama", "bogus"]
    print("✔ Setup check verified (provider order, placeholder key, Ollama models).")


def test_static_site():
    """The read-only static site: pages saved as files, links under the site's path, no server calls; visitor
    pages only with admin=False, and the admin pages with demo data by default."""
    import tempfile
    from pathlib import Path
    from aidwatch import static_site
    from aidwatch.web.templating import templates

    assert static_site.page_file("/") == "index.html" and static_site.page_file("/feed?period=all") == "feed/index.html"
    assert static_site.page_file("/overview?id=4") == "overview/4/index.html"
    assert static_site.page_file("/overview") == "overview/index.html"
    assert static_site.page_file("/signal/7") == "signal/7/index.html"
    assert static_site.site_link("/feed?query=AI+Act&period=all", "/PAF-v2/") == "/PAF-v2/feed/?query=AI+Act&period=all"
    assert static_site.site_link("/static/css/base.css?v=1", "/PAF-v2/") == "/PAF-v2/static/css/base.css?v=1"
    assert static_site.site_link("/signal/3", "/x/") == "/x/signal/3/" and static_site.site_link("https://a.b/c", "/x/") == "https://a.b/c"
    assert static_site.page_file("/review?status=rejected") == "review/rejected/index.html"
    assert static_site.page_file("/review") == static_site.page_file("/review?status=feed") == "review/index.html"
    assert static_site.site_link("/prospects.csv?x=1", "/x/", {"index.html"}) == static_site.MISSING

    out = Path(tempfile.mkdtemp()) / "site"
    counts = static_site.build(str(out), "/PAF-v2/", "https://example.github.io/PAF-v2/", admin=False)
    assert counts["signals"] == len(static_site.DEMO_SIGNALS) and counts["overviews"] == 1
    home, feed_page = (out / "index.html").read_text(), (out / "feed" / "index.html").read_text()
    overview, signal = (out / "overview" / "index.html").read_text(), (out / "signal" / "1" / "index.html").read_text()
    assert (out / ".nojekyll").exists() and (out / "static" / "js" / "static-site.js").exists()
    assert "News Watch" in home and 'href="/PAF-v2/overview/"' in home, "the toolbox home"
    assert "Supervisors turn to AI inventories" in overview and "css/prose.css" in overview and 'class="cite"' in overview
    assert 'href="/PAF-v2/feed/"' in overview and 'href="/PAF-v2/signal/1/"' in overview
    # No server behind the pages: no htmx calls, no Brief, no login; cards carry what the browser filters on
    for page in (home, overview, feed_page, signal):
        assert "hx-get=" not in page and "hx-post=" not in page and "Log in" not in page and "/login" not in page
        assert "js/static-site.js" in page, "script"
        assert "fictional demo data" in page, "note"
        assert "ago</span>" not in page, "age"
    assert feed_page.count("data-card ") == len(static_site.DEMO_SIGNALS) and 'data-href="/PAF-v2/signal/' in feed_page
    assert 'data-rank="' in feed_page and "/go/" not in signal, "no server: straight to the article"
    assert "Writing brief" not in feed_page and 'data-count-label' in feed_page
    assert 'data-copy="https://example.github.io/PAF-v2/signal/1"' in signal
    # The app is left as it was, and an unrelated folder is never wiped
    assert templates.env.globals["static_export"] is False
    try:
        static_site.build(str(Path(__file__).parent))
        raise AssertionError("must refuse to replace a folder that is not an earlier build")
    except RuntimeError as e:
        assert "not an earlier build" in str(e)
    assert not (out / "review").exists() and not (out / "settings").exists()

    # Default: the admin view, with demo data for every admin page
    from aidwatch import static_demo
    admin_out = Path(tempfile.mkdtemp()) / "site"
    counts = static_site.build(str(admin_out), "/PAF-v2/", "https://example.github.io/PAF-v2/")
    rejected = sum(1 for q in static_demo.DEMO_QUEUE if q[8] == "rejected")
    assert counts["signals"] == len(static_site.DEMO_SIGNALS) + len(static_demo.DEMO_QUEUE), "rejected ones too"
    read = lambda *parts: admin_out.joinpath(*parts, "index.html").read_text()
    review, prospects, runs = read("review"), read("prospects"), read("runs")
    assert static_demo.DEMO_QUEUE[0][2] in review and 'href="/PAF-v2/review/rejected/"' in review
    assert read("review", "rejected").count("data-review-card") == rejected
    assert "Northbridge Bank" in prospects and "Data platform alongside the core banking replacement" in prospects
    assert 'href="/PAF-v2/prospects/company/northbridge bank/"' in prospects and "Kessler" not in prospects, "not a fit hidden"
    assert "Northbridge Bank" in read("prospects", "company", "northbridge bank")
    assert "AI provider unreachable" in runs and "hx-get=" in runs, "kept: static-site.js stops the calls"
    assert "AI &amp; Data Watch · this week" in read("newsletters") and read("newsletters", "1") and read("settings")
    home = read()
    assert "Log in" not in home and 'action="#static-missing"' in home, "log out points nowhere"
    assert 'href="/PAF-v2/prospects.csv' not in prospects and static_site.MISSING in prospects
    assert "nothing can be changed here" in home and "fictional demo data" in home
    assert templates.env.globals["static_export"] is False and os.environ.get("ADMIN_USERNAME") != "static-site"

    # --demo (GitHub Pages): the sample data of demo/demo.db, from a copy that the build leaves unchanged
    from aidwatch import demo_db
    before = demo_db.DEMO_DB_PATH.read_bytes()
    sample_out = Path(tempfile.mkdtemp()) / "site"
    counts = static_site.build(str(sample_out), "/PAF-v2/", "https://example.github.io/PAF-v2/", sample=True)
    conn = sqlite3.connect(str(demo_db.DEMO_DB_PATH))
    total, overview = (conn.execute("SELECT COUNT(*) FROM items").fetchone()[0],
                       conn.execute("SELECT title FROM briefings WHERE status = 'published'").fetchone()[0])
    company = conn.execute("SELECT company, company_key FROM prospect_signals LIMIT 1").fetchone()
    conn.close()
    assert counts["signals"] == total and counts["overviews"] >= 1
    home = sample_out.joinpath("index.html").read_text(encoding="utf-8")
    assert "real articles from November 2026" in home and "fictional demo data" not in home
    assert overview.replace("&", "&amp;") in sample_out.joinpath("overview", "index.html").read_text(encoding="utf-8")
    assert company[0] in sample_out.joinpath("prospects", "index.html").read_text(encoding="utf-8")
    assert sample_out.joinpath("prospects", "company", company[1], "index.html").is_file()
    assert demo_db.DEMO_DB_PATH.read_bytes() == before, "the committed file is never changed by a build"
    print("✔ Static site verified (visitor and admin views, links under the site path, no server calls, demo data).")


def test_config_cache():
    """config.yaml is parsed again only when its text changes (a save from Settings, an edit by hand); every
    load_config call still returns its own AppConfig, so changing one never changes the next."""
    from aidwatch import config as config_module
    from aidwatch.config import load_config, save_config

    key = os.path.abspath(os.environ["CONFIG_PATH"])
    first = load_config()
    parsed = config_module._parsed[key][1]
    second = load_config()
    assert config_module._parsed[key][1] is parsed, "the same text is not parsed again"
    assert second is not first and second == first
    first.themes.append("Changed in memory")
    first.tiers["tier_1"] = 0
    assert "Changed in memory" not in load_config().themes and load_config().tiers["tier_1"] != 0

    # Edited by hand, then saved from Settings: each change is read at once
    set_test_config(show_prospects=not second.show_prospects)
    assert load_config().show_prospects is not second.show_prospects
    assert config_module._parsed[key][1] is not parsed
    restored = load_config()
    restored.show_prospects = second.show_prospects
    save_config(restored)
    assert load_config().show_prospects is second.show_prospects
    print("✔ Config cache verified (parsed once per change, each load its own copy).")


def test_newsletter_send_once():
    """A final issue is sent once: the send claims it first (final -> sending), so another post while it is being
    sent (a retry, a second tab, another admin), or after, sends nothing. A send that delivered nothing leaves the
    issue final, to send again once the problem is fixed."""
    import json
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.config import load_config
    from aidwatch.db import (
        claim_newsletter_send, create_newsletter, delete_newsletter, get_newsletter, get_newsletter_sends,
        set_newsletter_status,
    )
    from aidwatch.newsletter import MailError
    from aidwatch.web.routes import newsletters as routes

    keys = ("ADMIN_USERNAME", "ADMIN_PASSWORD", "SMTP_HOST", "MAIL_FROM")
    saved_env = {k: os.environ.get(k) for k in keys}
    os.environ.update(ADMIN_USERNAME="admin", ADMIN_PASSWORD="send-once-passphrase", SMTP_HOST="smtp.example.com",
                      MAIL_FROM="watch@example.com")
    saved_recipients = load_config().newsletter.recipients
    set_test_config(newsletter={"recipients": ["a@example.com", "b@example.com"]})
    real_send, sent = routes.send_issue, []
    same_site = {"origin": "http://testserver"}
    issue_id = create_newsletter("Send once", "2001-06-01", "2001-06-01", json.dumps([]))
    other_id = create_newsletter("Being sent", "2001-06-01", "2001-06-01", json.dumps([]))
    try:
        client = TestClient(main.app, base_url="http://testserver")
        client.post("/login", data={"username": "admin", "password": "send-once-passphrase"}, headers=same_site)
        send = lambda n: client.post(f"/newsletters/{n}/send", headers=same_site, follow_redirects=False)
        assert send(issue_id).status_code == 400, "a draft is not sent"

        # The final issue's Send button asks first and is disabled while the post runs (app.js), no inline script
        set_newsletter_status(issue_id, "final")
        page = client.get(f"/newsletters/{issue_id}").text
        assert ('data-confirm="Send this issue to 2 recipients? This cannot be undone." data-busy-label="Sending…"'
                in page) and "onsubmit" not in page and "onclick" not in page

        # Refused by the mail server, or delivered to nobody: still final
        def refuse(issue, html, recipients, **kwargs):
            raise MailError("Could not send through smtp.example.com:587: connection refused")
        routes.send_issue = refuse
        assert send(issue_id).status_code == 303 and get_newsletter(issue_id)["status"] == "final"
        assert "connection refused" in client.get(f"/newsletters/{issue_id}").text
        routes.send_issue = lambda issue, html, recipients, **kwargs: ([], {"a@example.com": "550 No such user"})
        assert send(issue_id).status_code == 303 and get_newsletter(issue_id)["status"] == "final"

        # While it is being sent, the issue is claimed: a second send at the same time gets nothing to send
        def deliver(issue, html, recipients, **kwargs):
            assert get_newsletter(issue_id)["status"] == "sending"
            assert not claim_newsletter_send(issue_id), "a second send at the same time is refused"
            sent.append(list(recipients))
            return list(recipients), {}
        routes.send_issue = deliver
        assert send(issue_id).status_code == 303
        assert get_newsletter(issue_id)["status"] == "sent" and sent == [["a@example.com", "b@example.com"]]
        assert len(get_newsletter_sends(issue_id)) == 1 and "Sent to 2 recipients." in client.get(
            f"/newsletters/{issue_id}").text
        # Posted again (the Back button, a retry): nothing is sent, and the page says why
        assert send(issue_id).status_code == 303 and len(sent) == 1
        assert "This issue was already sent." in client.get(f"/newsletters/{issue_id}").text

        # An issue another request is sending: no Send button, and a post sends nothing
        set_newsletter_status(other_id, "final")
        assert claim_newsletter_send(other_id)
        assert send(other_id).status_code == 303 and len(sent) == 1
        page = client.get(f"/newsletters/{other_id}").text
        assert "This issue is already being sent." in page and "This issue is being sent." in page
        assert f'action="/newsletters/{other_id}/send"' not in page
    finally:
        routes.send_issue = real_send
        set_test_config(newsletter={"recipients": saved_recipients})
        delete_newsletter(issue_id)
        delete_newsletter(other_id)
        for key, value in saved_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
    print("✔ Newsletter send verified (claimed before sending: never twice, final again when nothing went out).")


def test_no_inline_script():
    """Behaviour lives in static/js: no template has an inline <script> or an on* attribute, so the Content Security
    Policy allows scripts from the app's own files only, and a quote in some text can never become code."""
    import glob
    import re
    from fastapi.testclient import TestClient
    from aidwatch import main
    from aidwatch.security import SECURITY_HEADERS

    inline_script = re.compile(r"<script(?![^>]*\ssrc=)[^>]*>", re.IGNORECASE)
    handler = re.compile(r"(?:\s|%\}|\}\})on[a-z]+\s*=", re.IGNORECASE)
    for path in glob.glob(os.path.join("templates", "**", "*.html"), recursive=True):
        text = open(path, encoding="utf-8").read()
        assert not inline_script.search(text), f"inline <script> in {path}"
        assert not handler.search(text), f"on* attribute in {path}: {handler.search(text).group(0)}"
        assert "javascript:" not in text, f"javascript: link in {path}"

    script_src = next(d.strip() for d in SECURITY_HEADERS["Content-Security-Policy"].split(";")
                      if d.strip().startswith("script-src"))
    assert script_src == "script-src 'self'", script_src
    page = TestClient(main.app, base_url="http://testserver").get("/feed")
    assert "script-src 'self';" in page.headers["content-security-policy"]
    assert not inline_script.search(page.text) and '/static/js/theme.js' in page.text
    assert page.text.index("js/theme.js") < page.text.index("css/tailwind.css"), "the theme is set before paint"
    print("✔ No inline script verified (templates, rendered page, Content Security Policy).")


def test_daily_schedule():
    """A daily run missed while the machine slept still starts when it wakes, up to MISFIRE_GRACE_SECONDS late, and
    only once; a new run time from Settings keeps that."""
    from aidwatch import scheduler
    from aidwatch.config import AppConfig, ScheduleConfig

    saved = scheduler._scheduler
    scheduler._scheduler = None
    try:
        scheduler.init_scheduler(AppConfig(schedule=ScheduleConfig(hour=7, minute=0)))
        job = scheduler._scheduler.get_job(scheduler.JOB_ID)
        assert job.misfire_grace_time == scheduler.MISFIRE_GRACE_SECONDS >= 6 * 3600 and job.coalesce
        scheduler.reschedule_job(AppConfig(schedule=ScheduleConfig(hour=8, minute=30)))
        job = scheduler._scheduler.get_job(scheduler.JOB_ID)
        assert "hour='8'" in str(job.trigger) and "minute='30'" in str(job.trigger)
        assert job.misfire_grace_time == scheduler.MISFIRE_GRACE_SECONDS and job.coalesce
    finally:
        if scheduler._scheduler is not None:
            scheduler._scheduler.shutdown(wait=False)
        scheduler._scheduler = saved
    print("✔ Daily schedule verified (a run missed while asleep still starts, once).")



if __name__ == "__main__":
    run_tests()

