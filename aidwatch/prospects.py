"""
Prospect Watch: monitor companies in chosen industries and countries, extract need signals from
their public news, and draft consulting proposals for human review.

Compliance guardrails built into the pipeline (see README, "Prospect Watch"):
  - Company-level tracking only. The LLM is told to refer to people by role, never by name.
  - Public pages only. robots.txt is honoured and pages that reserve text-and-data-mining rights
    (TDM-Rep `tdm-reservation` meta tag) are not read in full: only the search snippet is used.
  - No full-text storage: only the LLM summary, a short evidence quote and the source link are kept.
  - Polite fetching: identified user agent, timeouts, a pause between page fetches.
  - Retention: signals and proposals older than `retention_days` are purged at each run.
  - Proposals are drafts; nothing is sent anywhere. A person approves or discards each one.

A company has at most one open draft: a run with new signals rewrites it instead of adding another, and a run
with no new signal leaves it (and the LLM) alone. Companies the team marked "Not a fit", and those matching the
exclusion list, get no proposal. Public tenders (aidwatch/tenders.py) come in as "tender" signals of their buyer.
"""
import json
import logging
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.robotparser
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Literal, Optional, Set

import trafilatura
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from aidwatch.config import AppConfig, ProspectsConfig, load_config
from aidwatch.db import (
    finish_ingestion_run,
    get_proposals,
    get_signals,
    init_db,
    insert_proposal,
    insert_signal,
    is_signal_url_seen,
    not_a_fit_keys,
    purge_prospect_data,
    start_ingestion_run,
    update_proposal,
)
from aidwatch.llm import LLMClient
from aidwatch.net import fetch_feed, fetch_text
from aidwatch.parser import (
    canonicalize_url, choose_published_date, credible_date, is_too_old, page_published_date, parse_date_to_utc,
)
from aidwatch.search import news_search
from aidwatch.tenders import fetch_tenders, is_open

logger = logging.getLogger("aidwatch.prospects")

USER_AGENT = "AIDWatchBot/1.0 (+company news monitoring; respects robots.txt and TDM opt-outs)"
FETCH_TIMEOUT = 15
EVIDENCE_MAX_CHARS = 300

# ISO 3166-1 alpha-2 -> (English name, DuckDuckGo region)
COUNTRIES: Dict[str, tuple] = {
    "FR": ("France", "fr-fr"), "BE": ("Belgium", "be-fr"), "CH": ("Switzerland", "ch-fr"),
    "LU": ("Luxembourg", "fr-fr"), "DE": ("Germany", "de-de"), "AT": ("Austria", "at-de"),
    "NL": ("Netherlands", "nl-nl"), "ES": ("Spain", "es-es"), "PT": ("Portugal", "pt-pt"),
    "IT": ("Italy", "it-it"), "GB": ("United Kingdom", "uk-en"), "IE": ("Ireland", "ie-en"),
    "DK": ("Denmark", "dk-da"), "SE": ("Sweden", "se-sv"), "NO": ("Norway", "no-no"),
    "FI": ("Finland", "fi-fi"), "PL": ("Poland", "pl-pl"), "CZ": ("Czechia", "cz-cs"),
    "US": ("United States", "us-en"), "CA": ("Canada", "ca-en"), "MA": ("Morocco", "fr-fr"),
}

SIGNAL_TYPES = [
    "funding", "m_and_a", "leadership_change", "expansion", "new_product", "partnership",
    "regulatory_pressure", "tech_transformation", "hiring", "tender", "restructuring", "results", "other",
]

LEGAL_SUFFIXES = {
    "sa", "sas", "sasu", "sarl", "se", "inc", "corp", "corporation", "ltd", "limited", "plc", "llc",
    "gmbh", "ag", "nv", "bv", "spa", "srl", "group", "groupe", "holding", "co", "company",
}


TENDER_INDUSTRY = "Public sector"
TENDER_BRIEF = ("A public tender notice published by {buyer}{where}. It is relevant only if the buyer asks for "
                "services close to our service lines; the company is the buyer.")


def country_name(code: str) -> str:
    return COUNTRIES.get(code.upper(), (code.upper(), ""))[0]


def country_region(code: str) -> str:
    return COUNTRIES.get(code.upper(), ("", "wt-wt"))[1]


def region_language(region: str) -> str:
    """The language of a DuckDuckGo region: "be-fr" -> "fr", "uk-en" -> "en"."""
    return (region or "").rsplit("-", 1)[-1].lower()


def exclusion_matcher(terms: List[str]) -> Callable[[str], bool]:
    """True for a text containing one of the terms as a whole word (ignoring case)."""
    words = [re.escape(t.strip()) for t in terms if t.strip()]
    if not words:
        return lambda text: False
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(words) + r")(?!\w)", re.I)
    return lambda text: bool(pattern.search(text or ""))


def company_key(name: str) -> str:
    """Stable key so "ACME Group SA" and "Acme" are the same prospect. Accents are dropped ("Société" -> "societe")."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))
    words = re.sub(r"[^a-z0-9 ]+", " ", plain).split()
    core = [w for w in words if w not in LEGAL_SUFFIXES]
    return "-".join(core or words)


def heat_score(prospect: Dict[str, Any], now: Optional[datetime] = None) -> int:
    """0-100: strongest signal and signal count, decayed by age (half-life 14 days)."""
    now = now or datetime.now(timezone.utc)
    base = 0.6 * (prospect.get("top_confidence") or 0) + 0.4 * min(100, (prospect.get("signal_count") or 0) * 20)
    last = parse_date_to_utc(prospect.get("last_signal_at") or "")
    age_days = max((now - last).total_seconds() / 86400, 0) if last else 30
    return round(base * math.pow(0.5, age_days / 14))


# ─────────────────────────────────────────────────────────────────────────────
# Compliance-aware fetching
# ─────────────────────────────────────────────────────────────────────────────

TDM_META = re.compile(r"<meta[^>]+name=[\"']tdm-reservation[\"'][^>]+content=[\"']1[\"']", re.I)
TDM_META_REVERSED = re.compile(r"<meta[^>]+content=[\"']1[\"'][^>]+name=[\"']tdm-reservation[\"']", re.I)


class PoliteFetcher:
    """Fetches article text only where robots.txt allows it and no TDM reservation is declared."""

    def __init__(self, delay_seconds: float = 1.0):
        self.delay_seconds = delay_seconds
        self._robots: Dict[str, Optional[urllib.robotparser.RobotFileParser]] = {}
        self._last_fetch = 0.0

    def _get(self, url: str) -> Optional[str]:
        # Links come from news search and feeds, so only public addresses are read
        return fetch_text(url, USER_AGENT, public_only=True, timeout=FETCH_TIMEOUT, max_bytes=2_000_000)

    def allowed_by_robots(self, url: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            try:
                body = self._get(origin + "/robots.txt")
                parser.parse((body or "").splitlines())
            except urllib.error.HTTPError as e:
                # A missing robots.txt (4xx) means no restriction; 401/403 and server errors mean stay away
                blocked = e.code in (401, 403) or e.code >= 500
                parser.parse(["User-agent: *", "Disallow: /"] if blocked else [])
            except Exception:
                parser = None  # unreachable: don't fetch the page either
            self._robots[origin] = parser
        parser = self._robots[origin]
        return bool(parser and parser.can_fetch(USER_AGENT, url))

    @staticmethod
    def reserves_tdm(html: str) -> bool:
        return bool(TDM_META.search(html) or TDM_META_REVERSED.search(html))

    def fetch_text(self, url: str, snippet: str) -> Dict[str, Any]:
        """Returns {"text", "mode", "date"} where mode is "full", "snippet:robots", "snippet:tdm" or "snippet:error".
        `date` is the publication date the page declares, read only when the page may be read in full."""
        try:
            if not self.allowed_by_robots(url):
                return {"text": snippet, "mode": "snippet:robots"}
            wait = self.delay_seconds - (time.monotonic() - self._last_fetch)
            if wait > 0:
                time.sleep(wait)
            self._last_fetch = time.monotonic()
            html = self._get(url)
            if not html:
                return {"text": snippet, "mode": "snippet:error"}
            if self.reserves_tdm(html):
                return {"text": snippet, "mode": "snippet:tdm"}
            text = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
            if len(text.strip()) > 100:
                return {"text": text.strip(), "mode": "full", "date": page_published_date(html, url)}
        except Exception as e:
            logger.debug(f"Fetch failed for {url}: {e}")
        return {"text": snippet, "mode": "snippet:error"}


# ─────────────────────────────────────────────────────────────────────────────
# LLM prompts and schemas
# ─────────────────────────────────────────────────────────────────────────────

class SignalOutput(BaseModel):
    is_relevant: bool = Field(description="True only if the item is mainly about one company that matches the brief")
    company: str = Field(description="Name of the company the item is about, or empty string if none")
    signal_type: Literal[tuple(SIGNAL_TYPES)] = Field(description="Kind of business event")
    title: str = Field(description="Short factual headline")
    summary: str = Field(description="1-2 sentences: what happened at the company. Refer to people by role only, never by name")
    evidence: str = Field(description="Short quote (max 25 words) from the content supporting the signal; no personal names")
    inferred_need: str = Field(description="1 sentence: the business or technology need this suggests for the company")
    confidence: int = Field(ge=0, le=100, description="How likely this reveals a real need a consultancy could address")


SIGNAL_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are a business analyst at a consultancy, spotting needs at potential client companies from public news. "
               "You never record personal data: describe people only by their role (e.g. 'the new CFO')."),
    ("human", """BRIEF:
{brief}

OUR SERVICE LINES:
{offers}

ITEM:
Source: {source_name}
Title: {raw_title}
Content:
{content}

TASK:
1. Decide `is_relevant`: the item must be mainly about ONE company matching the brief. Lists, market overviews,
   opinion pieces and items about unrelated companies are not relevant.
2. Give the `company` name (organisation only).
3. Classify `signal_type`.
4. Write `title`, `summary` and a short verbatim `evidence` quote. Do not include names of individuals.
5. State the `inferred_need` and score `confidence` (0-100):
   - 70-100: clear event creating a need close to our service lines (e.g. funding round + stated digital plans).
   - 40-69: plausible need, indirect.
   - 0-39: weak or no need.{reminder}"""),
])


class ProposalOutput(BaseModel):
    title: str = Field(description="Proposal title, e.g. 'Data platform for post-acquisition integration'")
    need: str = Field(description="The client's likely need, 1-2 sentences")
    project: str = Field(description="The project we propose, 2-4 sentences")
    why_now: str = Field(description="Why this is timely, citing the signals by their number, e.g. [1]")
    scope: str = Field(description="Indicative scope: phases, duration, team")
    contact_angle: str = Field(description="Suggested angle for a first contact, 1-2 sentences, no personal names")
    matched_offer: str = Field(description="Exact name of the closest service line, or 'None'")
    confidence: int = Field(ge=0, le=100, description="How well-founded the proposal is given the evidence")


PROPOSAL_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are a senior consulting partner drafting a short project proposal for a potential client, "
               "based only on public signals. Do not invent facts beyond the signals. Never include personal names."),
    ("human", """COMPANY: {company} ({industry}, {country})

OUR SERVICE LINES:
{offers}

RECENT SIGNALS:
{signals}

TASK: Draft one proposal for a project we could deliver for this company now. Ground every claim in the signals
and cite them as [n]. Prefer a project that matches one of our service lines; set `matched_offer` to its exact
name, or 'None' if none fits. If the evidence is thin, say so and lower `confidence`.{reminder}"""),
])


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline
# ─────────────────────────────────────────────────────────────────────────────

class ProspectPipeline:
    def __init__(self, config: Optional[AppConfig] = None, db_path: Optional[str] = None,
                 llm: Optional[LLMClient] = None, fetcher: Optional[PoliteFetcher] = None):
        self.config = config or load_config()
        self.cfg: ProspectsConfig = self.config.prospects
        self.llm = llm or LLMClient(output_language=self.config.output_language)
        self.fetcher = fetcher or PoliteFetcher()
        init_db(db_path)

    # ── Collection ──────────────────────────────────────────────────────────

    def _timelimit(self) -> str:
        days = self.cfg.lookback_days
        return "d" if days <= 1 else "w" if days <= 7 else "m"

    def search_news(self, query: str, region: str) -> List[Dict[str, Any]]:
        results = news_search(query, region=region, timelimit=self._timelimit(),
                              max_results=self.cfg.max_results_per_query)
        return [{
            "url": r["url"],
            "title": r["title"],
            "snippet": r["snippet"],
            "source_name": r["publisher"] or "News search",
            # When the search engine found the article: a hint, checked against the page's own date
            "published_at": r["search_date"],
        } for r in results]

    def read_feed(self, url: str) -> List[Dict[str, Any]]:
        feed = fetch_feed(url, USER_AGENT, timeout=FETCH_TIMEOUT)
        return [{
            "url": e.get("link", ""),
            "title": e.get("title", ""),
            "snippet": e.get("summary", "") or e.get("description", ""),
            "source_name": feed.feed.get("title", "") or "Company feed",
            "published_at": parse_date_to_utc(e.get("published_parsed") or e.get("updated_parsed")),
        } for e in feed.entries]

    def keywords_for(self, region: str) -> str:
        """Signal keywords in the language of the region's news; English (and unlisted languages) use the default."""
        return (self.cfg.keywords_by_language.get(region_language(region)) or self.cfg.signal_keywords).strip()

    def build_queries(self) -> List[Dict[str, Any]]:
        """Each query carries the brief the LLM checks results against."""
        queries = []
        for t in self.cfg.targets:
            where = f" in {country_name(t.country)}" if t.country else ""
            brief = (f"Watched company: {t.name}" + (f" ({t.website})" if t.website else "") +
                     f", {t.industry or 'any industry'}{where}. Only items about this company are relevant.")
            ctx = {"brief": brief, "target": t, "country": t.country.upper(), "industry": t.industry}
            region = country_region(t.country or "")
            queries.append({**ctx, "kind": "search", "label": t.name,
                            "query": f'"{t.name}" {self.keywords_for(region)}'.strip(), "region": region})
            for feed_url in t.rss:
                queries.append({**ctx, "kind": "rss", "label": f"{t.name} feed", "url": feed_url})
        for country in self.cfg.countries:
            for industry in self.cfg.industries:
                brief = (f"Companies in the {industry} industry operating in {country_name(country)}. "
                         f"Items about companies outside this industry or country are not relevant.")
                region = country_region(country)
                queries.append({"kind": "search", "label": f"{industry} · {country_name(country)}",
                                "query": f"{industry} {country_name(country)} {self.keywords_for(region)}".strip(),
                                "region": region, "brief": brief, "target": None,
                                "country": country.upper(), "industry": industry})
        return queries

    def collect_tenders(self, log_error) -> List[Dict[str, Any]]:
        """Open public tenders from the configured sources, as candidates for the analysis step."""
        tc = self.cfg.tenders
        if not tc.enabled:
            return []
        candidates = []
        for source in tc.sources:
            try:
                notices = fetch_tenders(source, self.cfg.countries, tc.cpv, tc.keywords, self.cfg.lookback_days,
                                        tc.max_results)
            except Exception as e:
                log_error(f"Tenders from {source.upper()} failed: {e}")
                continue
            for n in notices:
                if not is_open(n):
                    continue
                where = f" in {country_name(n['country'])}" if n.get("country") else ""
                query = {"kind": "tender", "label": n["source_name"], "target": None, "country": n.get("country") or "",
                         "industry": TENDER_INDUSTRY, "buyer": n.get("buyer") or "",
                         "brief": TENDER_BRIEF.format(buyer=n.get("buyer") or "a public buyer", where=where)}
                candidates.append({"url": n["url"], "title": n["title"], "snippet": n["snippet"],
                                   "source_name": n["source_name"], "published_at": n["published_at"],
                                   "deadline": n.get("deadline"), "query": query})
        return candidates

    # ── Run ─────────────────────────────────────────────────────────────────

    def run_pipeline(self, triggered_by: str = "manual",
                     progress: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        report = progress or (lambda update: None)
        start_time = datetime.now()
        run_id = start_ingestion_run(start_time.isoformat(), f"prospects-{triggered_by}")
        errors: List[str] = []
        llm_usage: Counter = Counter()
        stored = 0
        proposals = 0

        def log_error(msg: str) -> None:
            logger.warning(msg)
            errors.append(msg)
            report({"errors": len(errors)})

        try:
            purged = purge_prospect_data((datetime.now() - timedelta(days=self.cfg.retention_days)).isoformat())
            if purged:
                logger.info(f"Retention: purged {purged} prospect rows older than {self.cfg.retention_days} days.")

            candidates = self._collect(report, log_error)
            touched, stored = self._analyze(candidates, report, log_error, llm_usage)
            proposals = self._draft_proposals(touched, report, log_error, llm_usage)
            status = "SUCCESS"
        except Exception as e:
            logger.exception("Prospect Watch run crashed")
            errors.append(f"Run aborted: {e}")
            status = "FAILED"

        finish_time = datetime.now()
        finish_ingestion_run(run_id=run_id, finished_at=finish_time.isoformat(), status=status,
                             items_ingested=stored, errors_logged="\n".join(errors),
                             llm_usage=json.dumps(dict(llm_usage)))
        logger.info(f"Prospect Watch finished ({status}): {stored} signals, {proposals} proposals, {len(errors)} errors.")
        return {"run_id": run_id, "status": status, "items_ingested": stored, "proposals": proposals,
                "errors_count": len(errors), "duration_seconds": (finish_time - start_time).total_seconds()}

    def _collect(self, report, log_error) -> List[Dict[str, Any]]:
        queries = self.build_queries()
        report({"stage": "Collecting sources", "sources_done": 0, "sources_total": len(queries)})
        candidates: List[Dict[str, Any]] = []
        seen: Set[str] = set()
        for done, q in enumerate(queries, start=1):
            report({"current_item": q["label"]})
            try:
                results = self.search_news(q["query"], q["region"]) if q["kind"] == "search" else self.read_feed(q["url"])
                for r in results:
                    url = canonicalize_url(r["url"])
                    if url and url not in seen:
                        seen.add(url)
                        candidates.append({**r, "url": url, "query": q})
            except Exception as e:
                log_error(f"Source '{q['label']}' failed: {e}")
            report({"sources_done": done, "candidates": len(candidates)})
        if self.cfg.tenders.enabled:
            report({"current_item": "Public tenders"})
            for t in self.collect_tenders(log_error):
                url = canonicalize_url(t["url"])
                if url and url not in seen:
                    seen.add(url)
                    candidates.append({**t, "url": url})
            report({"candidates": len(candidates)})
        return candidates

    def _offers_text(self) -> str:
        return "\n".join(f"- {o.name}: {o.description}" for o in self.cfg.offers) or "- (none configured)"

    def _analyze(self, candidates, report, log_error, llm_usage: Counter):
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=self.cfg.lookback_days)
        touched: Dict[str, Dict[str, Any]] = {}
        stored = 0
        excluded = exclusion_matcher(self.cfg.exclude)
        excluded_keys = {company_key(t) for t in self.cfg.exclude if t.strip()}
        report({"stage": "Analyzing items", "processed": 0, "current_item": None})
        for processed, item in enumerate(candidates, start=1):
            report({"processed": processed - 1})
            # The feed's or the search engine's date. The date kept is never later, so this skips early
            listed = credible_date(item.get("published_at"), now)
            if (listed and listed < cutoff) or not item.get("title") or is_signal_url_seen(item["url"]):
                continue
            # The exclusion list is checked before any page is read or any model is called
            if excluded(item["title"]) or excluded(item["query"].get("buyer", "")):
                continue
            q = item["query"]
            report({"current_item": item["title"]})
            if q["kind"] == "tender":
                # The notice itself is the content, and the journal's publication date is reliable
                page = {"text": item.get("snippet", ""), "mode": "notice"}
                published, date_source = listed, ("feed" if listed else "unknown")
            else:
                page = self.fetcher.fetch_text(item["url"], item.get("snippet", ""))
                # Search engines and feeds often date an article when they found or updated it: the earliest
                # credible date wins, so months-old news does not make a company look active
                from_feed = q["kind"] == "rss"
                published, date_source = choose_published_date(
                    article=page.get("date"), feed=listed if from_feed else None,
                    search=None if from_feed else listed, now_utc=now)
            if is_too_old(published, date_source, self.cfg.lookback_days * 24, now):
                continue
            try:
                result = self.llm.structured(SIGNAL_PROMPT, SignalOutput, {
                    "brief": q["brief"], "offers": self._offers_text(), "source_name": item["source_name"],
                    "raw_title": item["title"], "content": (page["text"] or item["title"])[:3500],
                })
            except Exception as e:
                log_error(f"LLM error for {item['url']}: {e}")
                continue
            if not result:
                continue
            llm_usage[result["llm_model"]] += 1
            report({"current_model": result["llm_model"], "llm_usage": dict(llm_usage)})
            if not result["is_relevant"] or not result["company"].strip():
                continue

            target = q.get("target")
            # A tender's company is its buyer, as the notice names it
            company = target.name if target else (q.get("buyer") or result["company"]).strip()
            key = company_key(company)
            if not key or key in excluded_keys:
                continue
            deadline = item.get("deadline")
            signal_id = insert_signal({
                "company_key": key, "company": company, "country": q.get("country") or None,
                "industry": q.get("industry") or None, "is_target": 1 if target else 0,
                "signal_type": "tender" if q["kind"] == "tender" else result["signal_type"],
                "title": result["title"].strip(),
                "summary": result["summary"].strip(), "evidence": result["evidence"].strip()[:EVIDENCE_MAX_CHARS],
                "inferred_need": result["inferred_need"].strip(), "confidence": result["confidence"],
                "source_url": item["url"], "source_name": item["source_name"], "fetch_mode": page["mode"],
                "published_at": published.isoformat() if published else None,
                "date_source": date_source,
                "deadline": deadline.isoformat() if deadline else None,
                "llm_model": result["llm_model"], "created_at": datetime.now().isoformat(),
            })
            if signal_id:
                stored += 1
                report({"items_ingested": stored})
                if result["confidence"] >= self.cfg.min_confidence:
                    touched[key] = {"company": company, "country": q.get("country"), "industry": q.get("industry")}
        report({"processed": len(candidates)})
        return touched, stored

    def _draft_proposals(self, touched: Dict[str, Dict[str, Any]], report, log_error, llm_usage: Counter) -> int:
        """Draft a proposal for each company with new strong signals, or rewrite its open draft. Returns how many
        were drafted or rewritten."""
        report({"stage": "Drafting proposals", "current_item": None})
        since = (datetime.now() - timedelta(days=self.cfg.lookback_days)).isoformat()
        skipped = set(not_a_fit_keys()) | {company_key(t) for t in self.cfg.exclude if t.strip()}
        drafted = 0
        for key, info in touched.items():
            if key in skipped:
                continue
            report({"current_item": info["company"]})
            signals = [s for s in get_signals(company_key=key, since=since, limit=10)
                       if s["confidence"] >= self.cfg.min_confidence]
            if not signals:
                continue
            signal_ids = [s["id"] for s in signals]
            open_draft = next(iter(get_proposals(status="draft", company_key=key, limit=1)), None)
            if open_draft and sorted(json.loads(open_draft.get("signal_ids") or "[]")) == sorted(signal_ids):
                continue   # nothing new since the draft was written
            signals_text = "\n".join(
                f"[{i}] {s['published_at'] or s['created_at']} · {s['signal_type']} · {s['title']}: {s['summary']} "
                f"Evidence: \"{s['evidence']}\" Suggested need: {s['inferred_need']}"
                + (f" Response deadline: {s['deadline'][:10]}" if s.get("deadline") else "")
                for i, s in enumerate(signals, start=1))
            try:
                result = self.llm.structured(PROPOSAL_PROMPT, ProposalOutput, {
                    "company": info["company"], "industry": info["industry"] or "unknown industry",
                    "country": country_name(info["country"]) if info["country"] else "unknown country",
                    "offers": self._offers_text(), "signals": signals_text,
                })
            except Exception as e:
                log_error(f"Proposal failed for {info['company']}: {e}")
                continue
            if not result:
                continue
            llm_usage[result["llm_model"]] += 1
            now = datetime.now().isoformat()
            fields = {
                "title": result["title"], "need": result["need"], "project": result["project"],
                "why_now": result["why_now"], "scope": result["scope"], "contact_angle": result["contact_angle"],
                "matched_offer": result["matched_offer"], "confidence": result["confidence"],
                "signal_ids": json.dumps(signal_ids), "llm_model": result["llm_model"], "updated_at": now,
            }
            if open_draft:
                update_proposal(open_draft["id"], fields)
            else:
                insert_proposal({
                    **fields, "company_key": key, "company": info["company"], "country": info["country"],
                    "industry": info["industry"], "status": "draft", "created_at": now,
                })
            drafted += 1
        return drafted
