"""Writes a random SESSION_SECRET into `.env` unless a real one is set, for setup.cmd:
`python -m aidwatch.session_secret [path]`."""
import re
import secrets
import sys

PLACEHOLDERS = {"", "change-me"}


def ensure_session_secret(path: str = ".env") -> bool:
    """Set SESSION_SECRET in the file if missing or a placeholder. True if a new one was written."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    match = re.search(r"^SESSION_SECRET=([^\r\n]*)", text, re.M)
    if match and match.group(1).strip() not in PLACEHOLDERS:
        return False
    line = "SESSION_SECRET=" + secrets.token_urlsafe(48)
    text = text.replace(match.group(0), line, 1) if match else text.rstrip() + "\n" + line + "\n"
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return True


if __name__ == "__main__":
    written = ensure_session_secret(*sys.argv[1:2])
    print("      New random SESSION_SECRET written to .env." if written else "      SESSION_SECRET already set, kept.")
