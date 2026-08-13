"""Great-circle distance helpers."""

from __future__ import annotations

import numpy as np

EARTH_RADIUS_KM = 6371.0088

# Real road networks are longer than straight lines.  A detour factor of ~1.35
# is a standard planning approximation for road distance vs great-circle.
ROAD_DETOUR_FACTOR = 1.35


def haversine_km(
    lat1: np.ndarray | float,
    lon1: np.ndarray | float,
    lat2: np.ndarray | float,
    lon2: np.ndarray | float,
) -> np.ndarray:
    """Great-circle distance in kilometres. Broadcasting-friendly."""
    lat1r = np.radians(np.asarray(lat1, dtype=np.float64))
    lon1r = np.radians(np.asarray(lon1, dtype=np.float64))
    lat2r = np.radians(np.asarray(lat2, dtype=np.float64))
    lon2r = np.radians(np.asarray(lon2, dtype=np.float64))

    dlat = lat2r - lat1r
    dlon = lon2r - lon1r
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1r) * np.cos(lat2r) * np.sin(dlon / 2.0) ** 2
    a = np.clip(a, 0.0, 1.0)
    return 2.0 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(a))


def road_distance_km(
    lat1: np.ndarray | float,
    lon1: np.ndarray | float,
    lat2: np.ndarray | float,
    lon2: np.ndarray | float,
) -> np.ndarray:
    """Estimated road distance = great-circle x detour factor."""
    return haversine_km(lat1, lon1, lat2, lon2) * ROAD_DETOUR_FACTOR


def distance_matrix_km(
    a_lat: np.ndarray, a_lon: np.ndarray, b_lat: np.ndarray, b_lon: np.ndarray
) -> np.ndarray:
    """(len(a), len(b)) road distance matrix."""
    return road_distance_km(
        np.asarray(a_lat)[:, None],
        np.asarray(a_lon)[:, None],
        np.asarray(b_lat)[None, :],
        np.asarray(b_lon)[None, :],
    )
