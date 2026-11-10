"""Newsletter issues: composed by an admin from approved signals, then exported as Markdown or HTML.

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
from typing import Any, Dict, List, Tuple

# draft: editable. final: read-only, can be sent or reopened. sent: emailed, kept as a record.
ISSUE_STATUSES = ("draft", "final", "sent")

_EMAIL_RE = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")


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


def build_message(issue: Dict[str, Any], html: str, sender: str, recipient: str, subject_prefix: str = "") -> EmailMessage:
    """HTML email with the Markdown version as plain-text fallback."""
    msg = EmailMessage()
    msg["Subject"] = subject_prefix + " ".join(issue["title"].split())
    msg["From"] = sender
    msg["To"] = recipient
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=parseaddr(sender)[1].rpartition("@")[2] or None)
    msg.set_content(render_markdown(issue))
    msg.add_alternative(html, subtype="html")
    return msg


def send_issue(issue: Dict[str, Any], html: str, recipients: List[str], subject_prefix: str = "") -> Tuple[List[str], Dict[str, str]]:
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
                    smtp.send_message(build_message(issue, html, cfg["sender"], recipient, subject_prefix))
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
