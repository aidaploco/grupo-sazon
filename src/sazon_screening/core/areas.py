"""Service areas. ASSUMED placeholder list (Phase 1 §3); the client's real list
replaces this one file. Keys are normalised (lowercase, no accents)."""

from dataclasses import dataclass

from sazon_screening.core.models import Market


@dataclass(frozen=True)
class Area:
    name: str  # what we show and store
    market: Market


_AREAS: dict[str, tuple[Area, tuple[str, ...]]] = {
    "madrid": (Area("Madrid", "es"), ()),
    "barcelona": (Area("Barcelona", "es"), ("bcn",)),
    "valencia": (Area("Valencia", "es"), ()),
    "sevilla": (Area("Sevilla", "es"), ("seville",)),
    "malaga": (Area("Málaga", "es"), ()),
    "cdmx": (
        Area("Ciudad de México", "mx"),
        ("ciudad de mexico", "mexico city", "df", "d f", "mexico df", "distrito federal"),
    ),
    "guadalajara": (Area("Guadalajara", "mx"), ()),
    "monterrey": (Area("Monterrey", "mx"), ()),
    "puebla": (Area("Puebla", "mx"), ()),
}

# normalised spelling -> Area, including aliases
LOOKUP: dict[str, Area] = {}
for _key, (_area, _aliases) in _AREAS.items():
    LOOKUP[_key] = _area
    for _alias in _aliases:
        LOOKUP[_alias] = _area
