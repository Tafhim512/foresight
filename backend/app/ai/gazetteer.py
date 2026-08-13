"""Location gazetteer for the logistics MVP.

A closed, curated list of places with known coordinates.  The interpreter will
only ever place a warehouse at a location in this table -- it never guesses
coordinates, because a hallucinated latitude would silently corrupt an entire
simulation.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    latitude: float
    longitude: float
    aliases: tuple[str, ...] = ()
    country: str = "Bangladesh"


PLACES: tuple[Place, ...] = (
    Place("Dhaka", 23.8103, 90.4125, ("dacca",)),
    Place("Tejgaon", 23.7639, 90.3889, ("tejgaon dhaka",)),
    Place("Gazipur", 23.9999, 90.4203, ("gazipur sadar", "joydebpur")),
    Place("Narayanganj", 23.6238, 90.4990, ()),
    Place("Savar", 23.8583, 90.2667, ()),
    Place("Tongi", 23.8969, 90.4058, ()),
    Place("Keraniganj", 23.7000, 90.3667, ()),
    Place("Narsingdi", 23.9322, 90.7150, ()),
    Place("Munshiganj", 23.5422, 90.5305, ()),
    Place("Manikganj", 23.8617, 90.0003, ()),
    Place("Tangail", 24.2513, 89.9167, ()),
    Place("Mymensingh", 24.7471, 90.4203, ()),
    Place("Jamalpur", 24.9375, 89.9375, ()),
    Place("Kishoreganj", 24.4449, 90.7766, ()),
    Place("Chattogram", 22.3569, 91.7832, ("chittagong", "ctg")),
    Place("Cumilla", 23.4607, 91.1809, ("comilla",)),
    Place("Cox's Bazar", 21.4272, 92.0058, ("coxs bazar", "cox bazar")),
    Place("Feni", 23.0159, 91.3976, ()),
    Place("Noakhali", 22.8696, 91.0995, ()),
    Place("Brahmanbaria", 23.9571, 91.1119, ()),
    Place("Sylhet", 24.8949, 91.8687, ()),
    Place("Moulvibazar", 24.4829, 91.7774, ("maulvibazar",)),
    Place("Habiganj", 24.3745, 91.4155, ()),
    Place("Khulna", 22.8456, 89.5403, ()),
    Place("Jashore", 23.1697, 89.2137, ("jessore",)),
    Place("Kushtia", 23.9013, 89.1206, ()),
    Place("Satkhira", 22.7185, 89.0705, ()),
    Place("Bagerhat", 22.6516, 89.7859, ()),
    Place("Rajshahi", 24.3745, 88.6042, ()),
    Place("Bogura", 24.8465, 89.3773, ("bogra",)),
    Place("Pabna", 24.0064, 89.2372, ()),
    Place("Sirajganj", 24.4534, 89.7007, ()),
    Place("Naogaon", 24.7936, 88.9318, ()),
    Place("Rangpur", 25.7439, 89.2752, ()),
    Place("Dinajpur", 25.6217, 88.6354, ()),
    Place("Saidpur", 25.7776, 88.8918, ()),
    Place("Kurigram", 25.8072, 89.6295, ()),
    Place("Barishal", 22.7010, 90.3535, ("barisal",)),
    Place("Patuakhali", 22.3596, 90.3298, ()),
    Place("Bhola", 22.6859, 90.6482, ()),
    Place("Faridpur", 23.6070, 89.8429, ()),
    Place("Gopalganj", 23.0050, 89.8266, ()),
    Place("Madaripur", 23.1641, 90.1897, ()),
)


def _normalise(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).strip()


_INDEX: dict[str, Place] = {}
for _p in PLACES:
    _INDEX[_normalise(_p.name)] = _p
    for _a in _p.aliases:
        _INDEX[_normalise(_a)] = _p


def find_place(text: str) -> Place | None:
    """Exact-token lookup of a place inside free text.

    Deliberately conservative: it matches whole words only, so "cox" will not
    silently resolve to "Cox's Bazar" and a typo resolves to nothing (which
    triggers the clarification UI) rather than to the wrong city.
    """
    norm = _normalise(text)
    if not norm:
        return None

    if norm in _INDEX:
        return _INDEX[norm]

    words = norm.split()
    # Try the longest multi-word names first so "cox s bazar" beats "bazar".
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            candidate = " ".join(words[i : i + size])
            if candidate in _INDEX:
                return _INDEX[candidate]
    return None


def all_place_names() -> list[str]:
    return sorted(p.name for p in PLACES)


def place_by_name(name: str) -> Place | None:
    return _INDEX.get(_normalise(name))


def nearest_place(latitude: float, longitude: float) -> Place:
    """Closest gazetteer entry to a coordinate.

    Used when Foresight proposes a location itself (for example the centre of an
    under-served demand cluster): the coordinate is snapped to a known place so a
    proposed site is always somewhere that actually exists.
    """
    from app.sim.distance import haversine_km

    best = PLACES[0]
    best_d = float("inf")
    for p in PLACES:
        d = float(haversine_km(latitude, longitude, p.latitude, p.longitude))
        if d < best_d:
            best, best_d = p, d
    return best
