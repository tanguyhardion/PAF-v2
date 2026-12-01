"""Newsletter issues ("campaign generator"): an issue starts with the period's top picks, the signals the team
read and found most useful (interest_score), and an admin may add a few more by hand, remove picks, reorder and
reword. Then it is exported as Markdown or HTML, or emailed with links back to the app.

- **Top picks:** TOP_CHOICES signals (5 by default), ranked by interest; a signal more readers found Not useful
  than Useful is never picked. Each entry records `pick`: "auto" (top pick) or "manual" (added by hand).
- **Added by hand:** at most MAX_ADDED, chosen among the period's other signals.

Signals are grouped by theme in the exports, in the order the admin set: a theme comes where its first signal is.
The introduction can be drafted from the published Overview that covers the issue's period.

An issue stores a snapshot of each signal (title, summary, link, tags), so a later edit to the
signal or to the issue's wording never changes what an issue said.

A final issue can be emailed over SMTP. Sending is always started by an admin, never automatic.
"""
import json
import os
import re
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Any, Dict, List, Optional, Tuple

from aidwatch.citations import CITE_RE

# draft: editable. final: read-only, can be sent or reopened. sent: emailed, kept as a record.
ISSUE_STATUSES = ("draft", "final", "sent")

TOP_CHOICES = (3, 4, 5)   # how many top picks a new issue starts with
DEFAULT_TOP = 5
MAX_ADDED = 3             # signals an admin may add by hand on top of the picks
PICKS = ("auto", "manual")
# Interest of a signal: one point per reader who opened it, two per Useful vote, minus two per Not useful vote
VIEW_POINTS, VOTE_POINTS = 1, 2


def interest_score(feedback: Dict[str, int]) -> int:
    """How much the team engaged with a signal (feedback.summarise counts)."""
    fb = feedback or {}
    return (VIEW_POINTS * fb.get("views", 0)
            + VOTE_POINTS * (fb.get("likes", 0) - fb.get("dislikes", 0)))


def rank_by_interest(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Signals (with `feedback`, see feedback.attach_feedback) most interesting first, the AI score breaking ties."""
    return sorted(items, key=lambda i: (-interest_score(i.get("feedback")), -float(i.get("total_score") or 0),
                                        -int(i["id"])))


def top_picks(items: List[Dict[str, Any]], count: int = DEFAULT_TOP) -> List[Dict[str, Any]]:
    """The `count` most interesting signals, leaving out any that more readers found Not useful than Useful."""
    welcome = [i for i in items if (i.get("feedback") or {}).get("net", 0) >= 0]
    return rank_by_interest(welcome)[:max(0, count)]


def added_count(entries: List[Dict[str, Any]]) -> int:
    """Signals of an issue added by hand. Entries from before the picks existed count as picks."""
    return sum(1 for e in entries if e.get("pick") == "manual")

_EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


def snapshot_item(item: Dict[str, Any], pick: str = "auto") -> Dict[str, Any]:
    """The fields of a signal that an issue keeps, and how it got in (PICKS)."""
    return {
        "item_id": item["id"],
        "pick": pick if pick in PICKS else "auto",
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


def group_by_theme(items: List[Dict[str, Any]]) -> List[Tuple[str, List[Tuple[int, Dict[str, Any]]]]]:
    """[(theme, [(number, item)])]: themes in the order their first signal appears, signals keeping their order
    inside a theme, numbered 1, 2, 3... through the whole issue."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(item.get("theme") or "Other", []).append(item)
    numbered, n = [], 0
    for theme, members in groups.items():
        entries = []
        for item in members:
            n += 1
            entries.append((n, item))
        numbered.append((theme, entries))
    return numbered


def overview_intro(overview: Optional[Dict[str, Any]]) -> str:
    """An introduction drafted from an overview: its summary paragraph, without the citation numbers (the issue
    does not list the overview's sources)."""
    text = (overview or {}).get("overview") or ""
    return " ".join(CITE_RE.sub("", text).split()).replace(" .", ".").replace(" ,", ",")


def signal_link(app_url: str, item: Dict[str, Any]) -> str:
    """The signal's page in the app, or "" when the app's address is unknown."""
    return f"{app_url.rstrip('/')}/signal/{item['item_id']}" if app_url else ""


def render_markdown(issue: Dict[str, Any], app_url: str = "") -> str:
    lines = [f"# {issue['title']}", ""]
    if issue.get("intro", "").strip():
        lines += [issue["intro"].strip(), ""]
    for theme, entries in group_by_theme(issue_items(issue)):
        lines += [f"## {theme}", ""]
        for n, item in entries:
            lines += [
                f"### {n}. [{item['title']}]({item['url']})",
                f"*{item['source']} · {item['industry']}*",
                "",
                item["summary"],
                "",
            ]
            if app_url:
                lines += [f"[Read in AI & Data Watch]({signal_link(app_url, item)})", ""]
    lines.append(f"_Signals from {issue['date_from']} to {issue['date_to']}: what the team read and found useful._")
    if app_url:
        lines.append(f"_More in AI & Data Watch: {app_url.rstrip('/')}/feed_")
    return "\n".join(lines) + "\n"


# ── Email sending (generic SMTP) ───────────────────────────────────────────

class MailError(Exception):
    """A sending problem that can be shown to the admin as is."""


def parse_recipients(text: str) -> List[str]:
    """Addresses separated by new lines, commas or semicolons. Invalid ones raise, duplicates are dropped."""
    seen, result = set(), []
    for raw in re.split(r"[\n,;]+", text or ""):
        address = raw.strip()
        if not address:
            continue
        if not _EMAIL_RE.match(address):
            raise ValueError(f"Invalid email address: {address}")
        if address.lower() not in seen:
            seen.add(address.lower())
            result.append(address)
    return result


def smtp_settings() -> Dict[str, Any]:
    """SMTP settings from the environment. Raises MailError when sending is not configured."""
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("MAIL_FROM", "").strip()
    if not host or not sender:
        raise MailError("Email is not configured. Set SMTP_HOST and MAIL_FROM in .env.")
    if not _EMAIL_RE.match(parseaddr(sender)[1]):
        raise MailError("MAIL_FROM is not a valid address.")
    security = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
    if security not in ("starttls", "ssl", "none"):
        raise MailError("SMTP_SECURITY must be starttls, ssl or none.")
    try:
        port = int(os.getenv("SMTP_PORT", "").strip() or {"starttls": 587, "ssl": 465, "none": 25}[security])
    except ValueError:
        raise MailError("SMTP_PORT must be a number.")
    return {
        "host": host, "port": port, "security": security, "sender": sender,
        "user": os.getenv("SMTP_USER", "").strip(), "password": os.getenv("SMTP_PASSWORD", ""),
    }


def mail_configured() -> bool:
    try:
        smtp_settings()
        return True
    except MailError:
        return False


def build_message(issue: Dict[str, Any], html: str, sender: str, recipient: str, subject_prefix: str = "",
                  app_url: str = "") -> EmailMessage:
    """HTML email with the Markdown version as plain-text fallback."""
    msg = EmailMessage()
    msg["Subject"] = subject_prefix + " ".join(issue["title"].split())
    msg["From"] = sender
    msg["To"] = recipient
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=parseaddr(sender)[1].rpartition("@")[2] or None)
    msg.set_content(render_markdown(issue, app_url))
    msg.add_alternative(html, subtype="html")
    return msg


def send_issue(issue: Dict[str, Any], html: str, recipients: List[str], subject_prefix: str = "",
               app_url: str = "") -> Tuple[List[str], Dict[str, str]]:
    """Send one message per recipient, so addresses are not shared. Returns (delivered, {address: error})."""
    if not recipients:
        raise MailError("No recipient. Add recipients in Settings.")
    cfg = smtp_settings()
    delivered: List[str] = []
    failed: Dict[str, str] = {}
    try:
        smtp_class = smtplib.SMTP_SSL if cfg["security"] == "ssl" else smtplib.SMTP
        with smtp_class(cfg["host"], cfg["port"], timeout=30) as smtp:
            if cfg["security"] == "starttls":
                smtp.starttls()
            if cfg["user"]:
                smtp.login(cfg["user"], cfg["password"])
            for recipient in recipients:
                try:
                    smtp.send_message(build_message(issue, html, cfg["sender"], recipient, subject_prefix, app_url))
                    delivered.append(recipient)
                except smtplib.SMTPServerDisconnected:
                    raise
                except smtplib.SMTPException as e:
                    failed[recipient] = str(e)
    except (smtplib.SMTPException, OSError) as e:
        if not delivered:
            raise MailError(f"Could not send through {cfg['host']}:{cfg['port']}: {e}")
        # The connection dropped part-way: report who did not get it
        for recipient in recipients:
            if recipient not in delivered:
                failed.setdefault(recipient, str(e))
    return delivered, failed
