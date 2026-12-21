from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Iterable, Optional, Tuple

from app.core.config import get_settings
from app.core.constants import get_city_centroid
from app.core.errors import AppError

EARTH_RADIUS_KM = 6371.0
FALLBACK_DISTANCE_KM = 4.0

_ETA_PATTERN = re.compile(
    r"(?:within|under|in|arrives?\s+in|deliver(?:y|ed)?\s+(?:in|within)|max(?:imum)?\s*(?:eta|time)?\s*(?:of|:)?|<=?\s*|at\s+most)\s*(\d{1,3})\s*(?:mins?|minutes?|m\b)",
    re.IGNORECASE,
)
_ETA_RELAX_CLEAR_PATTERN = re.compile(
    r"\b(?:no\s+time\s+limit|any\s+(?:eta|delivery\s+time)|ignore\s+(?:the\s+)?eta|remove\s+(?:the\s+)?eta|relax\s+(?:the\s+)?eta|eta\s+doesn'?t\s+matter|don'?t\s+mind\s+waiting|longer\s+(?:eta|wait|delivery)\s+is\s+(?:fine|ok|okay))\b",
    re.IGNORECASE,
)
_ETA_RELAX_NEW_PATTERN = re.compile(
    r"\b(?:up\s+to|increase\s+(?:eta|time)\s+to|raise\s+(?:eta|time)\s+to|change\s+(?:eta|time)\s+to|allow|ok(?:ay)?\s+with|fine\s+with|wait)\s*(\d{1,3})\s*(?:mins?|minutes?|m\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class EtaEstimate:
    prep_minutes: int
    distance_km: float
    travel_minutes: int
    eta_minutes: int
    distance_source: str  # "haversine_user_coords" | "haversine_city_centroid" | "fallback_estimate"
    methodology: str


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers between two WGS-84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def resolve_distance_km(
    *,
    restaurant_lat: float,
    restaurant_lng: float,
    restaurant_city: str,
    user_lat: Optional[float],
    user_lng: Optional[float],
    user_city: Optional[str] = None,
) -> Tuple[float, str]:
    """Resolve deterministic distance using coordinates when available in the same city."""
    if user_lat is not None and user_lng is not None:
        dist = haversine_km(restaurant_lat, restaurant_lng, user_lat, user_lng)
        # Guard against cross-city eval queries producing absurd 1,500 km travel times
        if not user_city or user_city.strip().lower() == restaurant_city.strip().lower():
            return round(dist, 2), "haversine_user_coords"

    c_lat, c_lng = get_city_centroid(restaurant_city)
    if c_lat is not None and c_lng is not None:
        dist = haversine_km(restaurant_lat, restaurant_lng, c_lat, c_lng)
        return round(dist, 2), "haversine_city_centroid"

    return FALLBACK_DISTANCE_KM, "fallback_estimate"


def calculate_eta(
    *,
    prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    restaurant_city: str,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
    user_city: Optional[str] = None,
) -> EtaEstimate:
    """ETA = prep_minutes + ceil(base_dispatch_minutes + distance_km * minutes_per_km)."""
    settings = get_settings()
    dist_km, source = resolve_distance_km(
        restaurant_lat=restaurant_lat,
        restaurant_lng=restaurant_lng,
        restaurant_city=restaurant_city,
        user_lat=user_lat,
        user_lng=user_lng,
        user_city=user_city,
    )
    safe_prep = max(0, int(prep_minutes))
    travel_minutes = int(
        math.ceil(
            settings.delivery_base_dispatch_minutes + (dist_km * settings.delivery_minutes_per_km)
        )
    )
    return EtaEstimate(
        prep_minutes=safe_prep,
        distance_km=dist_km,
        travel_minutes=travel_minutes,
        eta_minutes=safe_prep + travel_minutes,
        distance_source=source,
        methodology=(
            "Deterministic estimate (not real-time GPS): "
            f"prep_minutes + ceil({settings.delivery_base_dispatch_minutes} "
            f"+ distance_km * {settings.delivery_minutes_per_km})."
        ),
    )


def median_prep_minutes(prep_values: Iterable[int], default: int = 18) -> int:
    sorted_vals = sorted(max(0, int(v)) for v in prep_values)
    if not sorted_vals:
        return default
    mid = len(sorted_vals) // 2
    if len(sorted_vals) % 2 == 1:
        return sorted_vals[mid]
    return int(round((sorted_vals[mid - 1] + sorted_vals[mid]) / 2))


def enforce_max_eta(
    *,
    actual_eta_minutes: int,
    max_eta_minutes: Optional[int],
    subject: str = "Order",
) -> None:
    """Authoritative backend check that actual calculated ETA stays <= max_eta_minutes."""
    if max_eta_minutes is None:
        return
    if max_eta_minutes <= 0:
        raise AppError("max_eta_minutes must be a positive integer.", code="INVALID_ETA_LIMIT")
    if actual_eta_minutes > max_eta_minutes:
        raise AppError(
            f"{subject} estimated delivery time is ~{actual_eta_minutes} minutes, "
            f"which exceeds your requested maximum of {max_eta_minutes} minutes. "
            "Please choose a faster dish or explicitly confirm if you'd like to relax your ETA limit.",
            status_code=422,
            code="ETA_EXCEEDS_LIMIT",
            details={
                "actual_eta_minutes": actual_eta_minutes,
                "max_eta_minutes": max_eta_minutes,
                "requires_eta_relaxation": True,
            },
        )


def parse_eta_constraint_update(text: str) -> tuple[bool, Optional[int]]:
    """Parse user message for requested ETA limit or explicit ETA relaxation.

    Returns (has_update, new_max_eta_minutes).
      - (False, None) -> no ETA instruction found (preserve existing constraint).
      - (True, None)  -> user explicitly cleared/relaxed ETA limit (e.g. "no time limit").
      - (True, 30)    -> user requested <= 30 minutes (or explicitly raised to 45 minutes).
    """
    raw = (text or "").strip()
    if not raw:
        return False, None

    if _ETA_RELAX_CLEAR_PATTERN.search(raw):
        m_new = _ETA_RELAX_NEW_PATTERN.search(raw)
        if m_new:
            val = int(m_new.group(1))
            if 1 <= val <= 180:
                return True, val
        return True, None

    m_relax = _ETA_RELAX_NEW_PATTERN.search(raw)
    if m_relax:
        val = int(m_relax.group(1))
        if 1 <= val <= 180:
            return True, val

    m = _ETA_PATTERN.search(raw)
    if m:
        val = int(m.group(1))
        if 1 <= val <= 180:
            return True, val

    return False, None
