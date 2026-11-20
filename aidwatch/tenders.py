"""
Public tenders for Prospect Watch: notices from public buyers that ask for IT, data, AI or consulting services.

Two sources, both free and without a key:
  - TED (Tenders Electronic Daily), the EU's journal of public tenders: the Search API v3, filtered by buyer
    country, CPV code (common procurement vocabulary, language-independent) and publication date;
  - BOAMP, France's journal of public tenders: its open-data API (Opendatasoft), filtered by French keywords and
    publication date.
Each notice becomes a candidate in the shape the Prospect Watch pipeline reads (url, title, snippet, source_name,
published_at) plus the buyer, its country and the response deadline. The pipeline's LLM step then judges whether
it fits the service lines, as for news.

The request and response formats follow the APIs' public documentation. They were written without access to the
live APIs, so parsing is tolerant (missing fields, language maps or lists), and any API error is raised with the
API's own message: the run log and Settings' Test button show it.
"""

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from aidwatch.net import fetch_json

logger = logging.getLogger("aidwatch.tenders")

USER_AGENT = "AIDWatchBot/1.0 (+public tender monitoring)"
TIMEOUT = 30

TED_SEARCH_URL = "https://api.ted.europa.eu/v3/notices/search"
TED_NOTICE_URL = "https://ted.europa.eu/en/notice/-/detail/{}"
TED_FIELDS = [
    "publication-number", "notice-title", "buyer-name", "buyer-country", "publication-date",
    "deadline-receipt-tender-date-lot", "classification-cpv", "links",
]
BOAMP_URL = "https://boamp-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/boamp/records"
BOAMP_NOTICE_URL = "https://www.boamp.fr/pages/avis/?q=idweb:{}"

# TED uses ISO 3166-1 alpha-3 country codes
ALPHA3 = {
    "FR": "FRA", "BE": "BEL", "LU": "LUX", "DE": "DEU", "NL": "NLD", "AT": "AUT", "CH": "CHE", "IT": "ITA",
    "ES": "ESP", "PT": "PRT", "IE": "IRL", "DK": "DNK", "SE": "SWE", "FI": "FIN", "PL": "POL", "CZ": "CZE",
    "NO": "NOR", "GB": "GBR",
}
ALPHA2 = {v: k for k, v in ALPHA3.items()}
# Languages to prefer when a TED field comes in several (English first, then the markets' languages)
LANGUAGES = ("eng", "en", "fra", "fr", "deu", "de", "nld", "nl")


# ── Tolerant field readers ───────────────────────────────────────────────────

def text_of(value: Any) -> str:
    """A readable string from a plain value, a list, or a {language: value} map (English preferred)."""
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (list, tuple)):
        for v in value:
            t = text_of(v)
            if t:
                return t
        return ""
    if isinstance(value, dict):
        lowered = {str(k).lower(): v for k, v in value.items()}
        for lang in LANGUAGES:
            if lang in lowered and text_of(lowered[lang]):
                return text_of(lowered[lang])
        return text_of(list(value.values()))
    return str(value)


def date_of(value: Any) -> Optional[datetime]:
    """The earliest date in "2026-11-18", "2026-11-18+01:00", "2026-11-18T12:00:00Z" or a list of them, as UTC."""
    values = value if isinstance(value, (list, tuple)) else [value]
    found = []
    for v in values:
        if not isinstance(v, str) or len(v) < 10:
            continue
        v = v.strip()
        try:
            if "T" in v:
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
                found.append(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
            else:
                found.append(datetime.fromisoformat(v[:10]).replace(tzinfo=timezone.utc))
        except ValueError:
            continue
    return min((d.astimezone(timezone.utc) for d in found), default=None)


def _snippet(*parts: str) -> str:
    return " · ".join(p for p in parts if p)[:1500]


# ── TED ──────────────────────────────────────────────────────────────────────

def ted_query(countries: Iterable[str], cpv: Iterable[str], since: date) -> str:
    """Expert query: published since `since`, by buyers in these countries, for these CPV codes."""
    parts = [f"publication-date >= {since:%Y%m%d}"]
    codes = [ALPHA3[c.upper()] for c in countries if c.upper() in ALPHA3]
    if codes:
        parts.append(f"buyer-country IN ({' '.join(codes)})")
    cpv = list(cpv)
    if cpv:
        parts.append(f"classification-cpv IN ({' '.join(cpv)})")
    return " AND ".join(parts)


def _ted_link(notice: Dict[str, Any], number: str) -> str:
    html = (notice.get("links") or {}).get("html") if isinstance(notice.get("links"), dict) else None
    url = text_of(html) if html else ""
    return url if url.startswith("https://") else TED_NOTICE_URL.format(number)


def parse_ted(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    notices = []
    for n in response.get("notices") or []:
        number = text_of(n.get("publication-number"))
        title = text_of(n.get("notice-title"))
        if not number or not title:
            continue
        buyer = text_of(n.get("buyer-name"))
        country = ALPHA2.get(text_of(n.get("buyer-country")).upper(), "")
        cpv = n.get("classification-cpv") or []
        notices.append({
            "url": _ted_link(n, number),
            "title": title,
            "buyer": buyer,
            "country": country,
            "published_at": date_of(n.get("publication-date")),
            "deadline": date_of(n.get("deadline-receipt-tender-date-lot")),
            "snippet": _snippet(title, f"Buyer: {buyer}" if buyer else "",
                                f"CPV: {', '.join(map(str, cpv[:6]))}" if isinstance(cpv, list) and cpv else ""),
            "source_name": "TED",
            "reference": number,
        })
    return notices


def fetch_ted(countries: Iterable[str], cpv: Iterable[str], since: date, limit: int) -> List[Dict[str, Any]]:
    payload = {"query": ted_query(countries, cpv, since), "fields": TED_FIELDS, "limit": limit, "page": 1}
    return parse_ted(fetch_json(TED_SEARCH_URL, USER_AGENT, payload=payload, timeout=TIMEOUT))


# ── BOAMP ────────────────────────────────────────────────────────────────────

def boamp_where(keywords: str, since: date) -> str:
    """ODSQL filter: published since `since` and mentioning any of the keywords ("a OR b" -> full-text terms)."""
    terms = [t.strip().replace('"', "") for t in keywords.split(" OR ") if t.strip()]
    where = f"dateparution >= date'{since:%Y-%m-%d}'"
    if terms:
        where += " AND (" + " OR ".join(f'"{t}"' for t in terms) + ")"
    return where


def parse_boamp(response: Dict[str, Any]) -> List[Dict[str, Any]]:
    notices = []
    for r in response.get("results") or []:
        ref = text_of(r.get("idweb"))
        title = text_of(r.get("objet"))
        if not ref or not title:
            continue
        buyer = text_of(r.get("nomacheteur"))
        url = text_of(r.get("url_avis"))
        kind = text_of(r.get("nature_libelle"))
        descriptors = r.get("descripteur_libelle")
        notices.append({
            "url": url if url.startswith("https://") else BOAMP_NOTICE_URL.format(ref),
            "title": title,
            "buyer": buyer,
            "country": "FR",
            "published_at": date_of(r.get("dateparution")),
            "deadline": date_of(r.get("datelimitereponse")),
            "snippet": _snippet(title, f"Acheteur : {buyer}" if buyer else "", kind,
                                ", ".join(descriptors) if isinstance(descriptors, list) else text_of(descriptors)),
            "source_name": "BOAMP",
            "reference": ref,
        })
    return notices


def fetch_boamp(keywords: str, since: date, limit: int) -> List[Dict[str, Any]]:
    from urllib.parse import urlencode

    params = {"where": boamp_where(keywords, since), "order_by": "dateparution desc", "limit": min(limit, 100)}
    return parse_boamp(fetch_json(f"{BOAMP_URL}?{urlencode(params)}", USER_AGENT, timeout=TIMEOUT))


# ── Both ─────────────────────────────────────────────────────────────────────

def fetch_tenders(source: str, countries: List[str], cpv: List[str], keywords: str, lookback_days: int,
                  limit: int) -> List[Dict[str, Any]]:
    """Notices from one source ("ted" or "boamp"), published in the last `lookback_days`. BOAMP only covers France,
    so it returns nothing when France is not among the countries. Raises when the source cannot be read."""
    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).date()
    if source == "ted":
        return fetch_ted(countries, cpv, since, limit)
    if source == "boamp":
        return fetch_boamp(keywords, since, limit) if "FR" in {c.upper() for c in countries} else []
    raise ValueError(f"unknown tender source: {source}")


def is_open(notice: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """False once the response deadline has passed (a notice without a deadline stays open)."""
    deadline = notice.get("deadline")
    return deadline is None or deadline >= (now or datetime.now(timezone.utc))


def test_tender_source(source: str, countries: List[str], cpv: List[str], keywords: str,
                       lookback_days: int) -> Dict[str, Any]:
    """Settings' Test button: read one source now, without AI and without storing anything.
    Same result shape as health.test_source."""
    result: Dict[str, Any] = {"ok": False, "error": None, "count": 0, "mode": "tenders", "newest": None, "samples": []}
    try:
        notices = fetch_tenders(source, countries, cpv, keywords, lookback_days, limit=10)
    except Exception as e:
        result["error"] = str(e)[:300]
        return result
    dates = [n["published_at"] for n in notices if n.get("published_at")]
    result.update(ok=True, count=len(notices), newest=max(dates).isoformat() if dates else None,
                  samples=[{"title": n["title"], "source": n["buyer"] or n["source_name"], "discovered": False}
                           for n in notices[:3]])
    return result
