"""
Where a signal happens: its `geography` tag (the added column items.geography).

The analysis gives a country when the item is about one country, a region when it spans several countries of one
region or the country is unsure, and "Global" when it is worldwide or cannot be told. The content decides first;
when it does not say, the publisher's country. fit_geography maps the model's answer onto these names, so the
feed filter only ever sees known places.

The feed's Place filter offers the regions, then the countries seen in signals, then Global. A region keeps the
signals tagged with it and with any of its countries.
"""

from typing import Dict, Iterable, List, Optional

GLOBAL = "Global"
REGIONS = ["Europe", "North America", "Latin America", "Asia-Pacific", "Middle East & Africa"]

# Country (English name, as stored) -> its region
COUNTRY_REGIONS: Dict[str, str] = {
    **{c: "Europe" for c in (
        "Luxembourg", "France", "Belgium", "Germany", "Netherlands", "Austria", "Switzerland", "Italy", "Spain",
        "Portugal", "Ireland", "United Kingdom", "Denmark", "Sweden", "Norway", "Finland", "Iceland", "Poland",
        "Czechia", "Slovakia", "Hungary", "Romania", "Bulgaria", "Greece", "Cyprus", "Malta", "Croatia", "Slovenia",
        "Estonia", "Latvia", "Lithuania", "Ukraine", "Serbia", "Liechtenstein", "Monaco", "Turkey")},
    **{c: "North America" for c in ("United States", "Canada")},
    **{c: "Latin America" for c in ("Mexico", "Brazil", "Argentina", "Chile", "Colombia", "Peru")},
    **{c: "Asia-Pacific" for c in (
        "China", "Japan", "South Korea", "India", "Singapore", "Australia", "New Zealand", "Hong Kong", "Taiwan",
        "Indonesia", "Malaysia", "Thailand", "Vietnam", "Philippines")},
    **{c: "Middle East & Africa" for c in (
        "United Arab Emirates", "Saudi Arabia", "Qatar", "Israel", "Egypt", "Morocco", "South Africa", "Nigeria",
        "Kenya")},
}

# Other names a model may give -> the stored name
ALIASES: Dict[str, str] = {
    "usa": "United States", "us": "United States", "u.s.": "United States", "united states of america": "United States",
    "america": "United States", "uk": "United Kingdom", "u.k.": "United Kingdom", "great britain": "United Kingdom",
    "britain": "United Kingdom", "england": "United Kingdom", "scotland": "United Kingdom",
    "czech republic": "Czechia", "holland": "Netherlands", "the netherlands": "Netherlands", "korea": "South Korea",
    "republic of korea": "South Korea", "uae": "United Arab Emirates", "türkiye": "Turkey", "turkiye": "Turkey",
    "eu": "Europe", "european union": "Europe", "eurozone": "Europe", "emea": "Europe", "apac": "Asia-Pacific",
    "asia": "Asia-Pacific", "asia pacific": "Asia-Pacific", "middle east": "Middle East & Africa",
    "africa": "Middle East & Africa", "mena": "Middle East & Africa", "latam": "Latin America",
    "south america": "Latin America", "worldwide": GLOBAL, "world": GLOBAL, "international": GLOBAL,
    "global": GLOBAL,
}

_KNOWN = {name.casefold(): name for name in [*COUNTRY_REGIONS, *REGIONS, GLOBAL]}


def fit_geography(value: Optional[str]) -> str:
    """The stored name of the place the model gave: a known country or region, else Global."""
    key = " ".join((value or "").split()).strip(" .").casefold()
    return _KNOWN.get(key) or ALIASES.get(key) or GLOBAL


def region_of(place: Optional[str]) -> Optional[str]:
    """The region of a country, the region itself for a region, None for Global or no tag."""
    if place in REGIONS:
        return place
    return COUNTRY_REGIONS.get(place or "")


def places_for(choice: str) -> Optional[List[str]]:
    """The geography values the Place filter keeps for a choice: a region with its countries, a country, or
    Global. None for "all" (no filter)."""
    if not choice or choice == "all":
        return None
    if choice in REGIONS:
        return [choice] + sorted(c for c, r in COUNTRY_REGIONS.items() if r == choice)
    return [choice]


def place_options(seen: Iterable[str]) -> List[tuple]:
    """The Place filter's choices: All, the regions, the countries seen in signals (by name), then Global."""
    countries = sorted({p for p in seen if p in COUNTRY_REGIONS})
    return [("all", "All")] + [(r, r) for r in REGIONS] + [(c, c) for c in countries] + [(GLOBAL, GLOBAL)]


def place_keys(place: Optional[str]) -> str:
    """The places a signal belongs to, for the static site's filter: "luxembourg|europe" ("" with no tag)."""
    if not place:
        return ""
    region = region_of(place)
    return "|".join(p.casefold() for p in dict.fromkeys([place, region]) if p)
