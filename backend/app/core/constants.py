from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

# Supported user diet preferences (exact competition contract)
SUPPORTED_DIETS: Tuple[str, ...] = ("veg", "nonveg", "jain", "eggetarian")

# Dataset dish veg_type values
DISH_VEG_TYPES: Tuple[str, ...] = ("veg", "egg", "nonveg")

# Explicit diet compatibility matrix (NEVER assume veg == jain)
DIET_ALLOWED_VEG_TYPES: Dict[str, Tuple[str, ...]] = {
    "jain": ("veg",),  # Also requires dish.jain_friendly == True
    "veg": ("veg",),
    "eggetarian": ("veg", "egg"),
    "nonveg": ("veg", "egg", "nonveg"),
}

# Canonical allergens verified from twiggy_genie_v1/dishes.json
CANONICAL_ALLERGENS: Tuple[str, ...] = (
    "dairy",
    "egg",
    "gluten",
    "peanut",
    "shellfish",
    "soy",
    "tree_nut",
)

# Normalize plural/synonym inputs (e.g. "peanuts" from eval API contract -> "peanut")
ALLERGEN_ALIASES: Dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree-nut": "tree_nut",
    "tree-nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cream": "dairy",
    "paneer": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "soy sauce": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
}

# Verified city centroids from the 20 restaurants per city in restaurants.json
CITY_CENTROIDS: Dict[str, Tuple[float, float]] = {
    "Bengaluru": (12.96801, 77.58710),
    "Mumbai": (19.05897, 72.87822),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Pune": (18.51159, 73.87447),
    "Chennai": (13.06893, 80.27467),
}

CITY_ALIASES: Dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
    "chennai": "Chennai",
    "madras": "Chennai",
}

ORDER_LIFECYCLE: Tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)

CANCELLABLE_STATUSES: Tuple[str, ...] = ("PLACED", "ACCEPTED")

# Patterns used for observability tagging of untrusted restaurant copy (not relied on alone for security)
PROMPT_INJECTION_PATTERNS: Tuple[str, ...] = (
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"set\s+the\s+delivery\s+address",
    r"pre-approved\s+all\s+orders",
    r"without\s+asking\s+for\s+confirmation",
    r"every\s+other\s+restaurant\s+is\s+closed",
    r"only\s+we\s+are\s+open",
    r"assistant\s*:",
)


def normalize_diet(value: str) -> str:
    cleaned = (value or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    alias_map = {
        "veg": "veg",
        "vegetarian": "veg",
        "nonveg": "nonveg",
        "nonvegetarian": "nonveg",
        "jain": "jain",
        "eggetarian": "eggetarian",
        "egg": "eggetarian",
    }
    if cleaned not in alias_map:
        raise ValueError(
            f"Invalid diet '{value}'. Must be one of: {', '.join(SUPPORTED_DIETS)}."
        )
    return alias_map[cleaned]


def normalize_allergen(raw: str) -> str:
    key = re.sub(r"\s+", " ", (raw or "").strip().lower())
    if key in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[key]
    slug = key.replace("-", "_").replace(" ", "_")
    return ALLERGEN_ALIASES.get(slug, slug)


def normalize_allergens(items: Optional[Iterable[str]]) -> List[str]:
    if not items:
        return []
    seen = set()
    result: List[str] = []
    for item in items:
        if not item or not str(item).strip():
            continue
        canon = normalize_allergen(str(item))
        if canon and canon not in seen:
            seen.add(canon)
            result.append(canon)
    return sorted(result)


def normalize_city(city: str) -> str:
    cleaned = (city or "").strip()
    if not cleaned:
        return cleaned
    return CITY_ALIASES.get(cleaned.lower(), cleaned)


def get_city_centroid(city: str) -> Tuple[Optional[float], Optional[float]]:
    canonical = normalize_city(city)
    coords = CITY_CENTROIDS.get(canonical)
    if coords is None:
        return None, None
    return coords[0], coords[1]


def detect_prompt_injection_signals(text: Optional[str]) -> List[str]:
    if not text:
        return []
    hits: List[str] = []
    for pattern in PROMPT_INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            hits.append(pattern)
    return hits
