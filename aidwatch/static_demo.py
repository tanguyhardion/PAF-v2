"""
Fictional data for the admin pages of the static preview (aidwatch/static_site.py): signals waiting for review or
rejected, prospects with proposals and follow-up, a few runs with per-source stats, and a newsletter draft.

Every company, person and article here is made up. Dates are set relative to the build day.
"""

import json
from datetime import datetime, timedelta
from typing import Any, Dict, List

# Signals still to review, or rejected: (days ago, source, title, summary, theme, industry, score, rationale,
# status, reject reason)
DEMO_QUEUE = [
    (0, "Banking Tech Weekly", "Regional bank tests AI to draft answers to supervisory questionnaires",
     "The bank's compliance team uses a language model to pre-fill answers from past submissions, with a "
     "reviewer signing off each one.", "Artificial Intelligence & ML", "Financial Services", 74,
     "AI in compliance work at a bank in our markets.", "pending", None),
    (0, "Data Platform Journal", "Insurers compare data mesh and central platform models",
     "A survey of twelve European insurers finds most keep a central platform team while giving business "
     "domains ownership of their data products.", "Developer Tools & Infrastructure", "Financial Services", 66,
     "Data organisation question raised by insurance clients.", "pending", None),
    (1, "Policy Brief", "Consultation opens on AI literacy duties for employers",
     "The consultation asks how staff training on AI should be documented and what counts as sufficient "
     "literacy for different roles.", "Policy, Regulation & Society", "Cross-Industry", 63,
     "A compliance duty that reaches every client.", "pending", None),
    (2, "Vendor Newsroom", "Vendor launches 'revolutionary' AI suite for every industry",
     "A press release announcing a new product range, without customers, prices or figures.",
     "Enterprise Software & Cloud", "Technology", 31, "Promotional, nothing to cite.", "rejected", "promotional"),
    (3, "Gadget Daily", "New smartphone ships with on-device assistant",
     "A consumer phone launch with an assistant that runs without a network connection.",
     "Hardware & Semiconductors", "Consumer & Retail", 22, "Consumer news outside our scope.", "rejected", "off_topic"),
]

# Companies seen in prospect searches: key -> (company, country, industry, owner, stage, notes, not a fit)
DEMO_COMPANIES = {
    "northbridge bank": ("Northbridge Bank", "LU", "Banking", "Claire M.", "Qualified",
                         "Met the COO at a conference; follow up after their Q1 results.", False),
    "atlas assurances": ("Atlas Assurances", "FR", "Insurance", "Julien P.", "Contacted", "", False),
    "meridian asset management": ("Meridian Asset Management", "BE", "Asset management", "", "New", "", False),
    "ministere des services numeriques": ("Ministère des Services Numériques", "FR", "Public sector", "", "New", "",
                                          False),
    "kessler versicherung": ("Kessler Versicherung", "DE", "Insurance", "", "New",
                             "Already served by a group framework contract.", True),
}

# Prospect signals: (company key, days ago, type, title, summary, evidence, inferred need, confidence, source,
# deadline in days or None)
DEMO_PROSPECT_SIGNALS = [
    ("northbridge bank", 1, "tech_transformation", "Northbridge Bank announces a core banking replacement",
     "The bank will replace its core system over three years and build a new data platform alongside it.",
     "\"We will modernise our data foundations in parallel with the core migration.\"",
     "Data platform design and migration support", 86, "Banking Tech Weekly", None),
    ("northbridge bank", 4, "leadership_change", "Northbridge Bank names a new Chief Data Officer",
     "The new CDO joins from a larger European bank and will lead data governance and analytics.",
     "Appointment announced in the bank's press release.", "Data governance operating model", 72,
     "Fintech Daily", None),
    ("atlas assurances", 2, "new_product", "Atlas Assurances plans AI-assisted claims for home insurance",
     "The insurer wants to extend a motor-claims pilot to home claims next year.",
     "Mentioned in the annual results presentation.", "Scaling a GenAI use case with controls", 78,
     "Insurance Tech Review", None),
    ("meridian asset management", 3, "regulatory_pressure", "Meridian prepares for new fund reporting rules",
     "The asset manager is reviewing its reporting chain ahead of new supervisory templates.",
     "Job posting for a regulatory reporting lead.", "Reporting automation and data quality", 64,
     "Fund Industry News", None),
    ("ministere des services numeriques", 2, "tender", "Framework contract for data and AI services",
     "A four-year framework for data engineering, analytics and AI use cases, in two lots.",
     "Published tender notice.", "Data & AI delivery capacity", 70, "BOAMP", 18),
    ("kessler versicherung", 5, "partnership", "Kessler Versicherung signs a cloud partnership",
     "The insurer moves its analytics workloads to a public cloud provider.",
     "Joint press release.", "Cloud data platform", 58, "Cloud Ledger", None),
]

# Proposals: (company key, title, need, project, why now, scope, contact angle, offer, confidence,
# signal indexes in DEMO_PROSPECT_SIGNALS, status)
DEMO_PROPOSALS = [
    ("northbridge bank", "Data platform alongside the core banking replacement",
     "A data platform that keeps reporting running while the core system is replaced [1].",
     "Design the target data platform and a migration path for reporting and analytics.",
     "The programme starts this year and a new CDO is setting priorities [2].",
     "Architecture, data governance, first two reporting domains.",
     "Offer the new CDO a short assessment of the data foundations.", "Data platform", 84, [0, 1], "draft"),
    ("atlas assurances", "Scaling AI-assisted claims with controls",
     "Extend the claims assistant to home insurance with review and monitoring [1].",
     "Industrialise the pilot: evaluation, human review, monitoring and AI Act documentation.",
     "The extension is planned for next year [1].", "Use case scaling, MLOps, governance.",
     "Share lessons from comparable insurance deployments.", "AI & automation", 76, [2], "draft"),
    ("meridian asset management", "Automated regulatory reporting chain",
     "A reliable reporting chain for the new templates [1].",
     "Map data lineage, automate controls and build the new templates.",
     "They are hiring for it now [1].", "Lineage, controls, reporting.",
     "A short note on what the new templates change.", "Data platform", 62, [3], "approved"),
]

# Past runs: (days ago, hours, trigger, status, items, errors)
DEMO_RUNS = [
    (0, 7, "scheduled", "SUCCESS", 6, ""),
    (0, 8, "prospects-scheduled", "SUCCESS", 3, ""),
    (1, 7, "scheduled", "SUCCESS", 4, "Source 'Example feed' failed: HTTP 503"),
    (2, 7, "scheduled", "SUCCESS", 0, ""),
    (2, 15, "manual", "FAILED", 0, "Run aborted: AI provider unreachable"),
]


def score_breakdown(score: float) -> str:
    """The score breakdown a demo signal stores (shown in the signal detail's score tooltip)."""
    return json.dumps({"tier": {"raw_score": 70, "weight": 0.3, "tier_name": "tier_2"},
                       "relevance": {"raw_score": score, "weight": 0.5},
                       "recency": {"raw_score": 80, "weight": 0.2}})


def _source_stats(config, failed: bool) -> Dict[str, Dict[str, Any]]:
    """Per-source stats as a run stores them (health.py), for the configured sources."""
    from aidwatch.health import empty_source_stats, rss_source_id, search_source_id

    keys = [rss_source_id(r.url) for r in config.sources.rss if r.enabled]
    keys += [search_source_id(q.name) for q in config.sources.search_queries if q.enabled]
    out = {}
    for n, key in enumerate(keys):
        stats = empty_source_stats()
        if failed and n == 0:
            stats["error"] = "HTTP 503"
        else:
            stats.update(found=8 + n % 5, added=n % 3, already_known=5 + n % 4, too_old=1 + n % 2)
        out[key] = stats
    return out


def load_admin_demo(now: datetime, approved_ids: List[int]) -> None:
    """Add the admin data to the demo database set up by static_site.load_demo (DATABASE_PATH is set)."""
    from aidwatch.config import load_config
    from aidwatch.db import (
        create_newsletter, finish_ingestion_run, get_item_by_id, insert_item, insert_proposal, insert_signal,
        set_company_followup, set_item_review, set_run_stats, start_ingestion_run, update_newsletter,
    )
    from aidwatch.newsletter import snapshot_item

    for n, (ago, source, title, summary, theme, industry, score, why, status, reason) in enumerate(DEMO_QUEUE):
        when = now - timedelta(days=ago, hours=n + 1)
        item_id = insert_item({
            "canonical_url": f"https://example.com/demo/queue/{n + 1}", "title": title, "source_name": source,
            "published_at": when.isoformat(), "ingested_date": when.strftime("%Y-%m-%d"), "summary": summary,
            "theme": theme, "industry": industry, "tier_score": 70.0, "relevance_score": float(score),
            "recency_score": 80.0, "total_score": float(score), "score_breakdown_json": score_breakdown(score), "raw_text": "",
            "created_at": when.isoformat(), "date_source": "feed", "found_at": when.isoformat(),
            "relevance_rationale": why,
        })
        if status != "pending":
            set_item_review(item_id, status, reason)

    signal_ids: List[int] = []
    for n, (key, ago, kind, title, summary, evidence, need, confidence, source, deadline) in enumerate(
            DEMO_PROSPECT_SIGNALS):
        company, country, industry = DEMO_COMPANIES[key][:3]
        when = now - timedelta(days=ago, hours=n)
        signal_ids.append(insert_signal({
            "company_key": key, "company": company, "country": country, "industry": industry, "is_target": 0,
            "signal_type": kind, "title": title, "summary": summary, "evidence": evidence, "inferred_need": need,
            "confidence": confidence, "source_url": f"https://example.com/demo/prospect/{n + 1}",
            "source_name": source, "fetch_mode": "notice" if kind == "tender" else "page",
            "published_at": when.isoformat(), "llm_model": "demo", "created_at": when.isoformat(),
            "date_source": "feed", "deadline": (now + timedelta(days=deadline)).isoformat() if deadline else None,
        }))
    for key, (_, _, _, owner, stage, notes, not_a_fit) in DEMO_COMPANIES.items():
        set_company_followup(key, owner, stage, notes, not_a_fit)
    for key, title, need, project, why_now, scope, angle, offer, confidence, refs, status in DEMO_PROPOSALS:
        company, country, industry = DEMO_COMPANIES[key][:3]
        insert_proposal({
            "company_key": key, "company": company, "country": country, "industry": industry, "title": title,
            "need": need, "project": project, "why_now": why_now, "scope": scope, "contact_angle": angle,
            "matched_offer": offer, "confidence": confidence, "signal_ids": json.dumps([signal_ids[i] for i in refs]),
            "status": status, "llm_model": "demo", "created_at": now.isoformat(), "updated_at": now.isoformat(),
        })

    config = load_config()
    for ago, hour, trigger, status, items, errors in reversed(DEMO_RUNS):
        start = (now - timedelta(days=ago)).replace(hour=hour)
        run_id = start_ingestion_run(start.isoformat(), trigger)
        finish_ingestion_run(run_id, (start + timedelta(minutes=4)).isoformat(), status, items, errors,
                             json.dumps({"demo-model": items * 3} if items else {}))
        if status == "SUCCESS" and not trigger.startswith("prospects-"):
            by_source = _source_stats(config, failed=bool(errors))
            set_run_stats(run_id, {
                "sources": len(by_source), "sources_failed": 1 if errors else 0, "collected": 40 + items,
                "stored": items, "already_known": 30, "too_old": 4, "dated_by_feed": items, "by_source": by_source,
            })

    approved = [get_item_by_id(i) for i in approved_ids[:5]]
    issue_id = create_newsletter("AI & Data Watch · this week", (now - timedelta(days=6)).strftime("%Y-%m-%d"),
                                 now.strftime("%Y-%m-%d"), json.dumps([snapshot_item(i) for i in approved]))
    update_newsletter(issue_id, "AI & Data Watch · this week",
                      "Supervisors are asking banks for AI inventories, and insurers report measured gains.",
                      json.dumps([snapshot_item(i) for i in approved]))
