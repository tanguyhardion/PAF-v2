"""Small context builders shared by several route modules."""

from fastapi import HTTPException

from aidwatch.config import load_config


def prospects_shown() -> bool:
    """Whether the Prospect Watch module is shown (Settings, "Show in the toolbox")."""
    return load_config().show_prospects


def require_prospects_shown() -> None:
    """Route dependency: the Prospect Watch pages do not exist while the module is hidden."""
    if not prospects_shown():
        raise HTTPException(status_code=404, detail="Not found")


def tag_options() -> dict:
    """The configured theme and industry taxonomy, for the tag dropdowns."""
    config = load_config()
    return {"themes": config.themes, "industries": config.industries}
