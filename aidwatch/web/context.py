"""Small context builders shared by several route modules."""

from aidwatch.config import load_config


def tag_options() -> dict:
    """The configured theme and industry taxonomy, for the tag dropdowns."""
    config = load_config()
    return {"themes": config.themes, "industries": config.industries}
