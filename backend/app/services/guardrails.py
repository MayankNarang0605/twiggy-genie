from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.core.constants import (
    DIET_ALLOWED_VEG_TYPES,
    DISH_VEG_TYPES,
    detect_prompt_injection_signals,
    normalize_allergens,
    normalize_diet,
)
from app.core.errors import GuardrailViolationError
from app.models.catalog import Dish, Restaurant
from app.models.user import User

ALLERGEN_METADATA_NOTE = (
    "Allergen safety is checked against dataset metadata only; "
    "kitchen cross-contamination is not independently verified."
)


@dataclass(frozen=True)
class SafetyCheckResult:
    allowed: bool
    blocked_codes: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    metadata_note: Optional[str] = None


def check_diet_compatibility(
    *,
    user_diet: str,
    veg_type: Any,
    jain_friendly: Any,
) -> tuple[bool, Optional[str], Optional[str]]:
    """Deterministic backend diet check. Unknown classifications are NEVER treated as safe."""
    try:
        diet = normalize_diet(user_diet)
    except ValueError:
        return False, "DIETARY_METADATA_UNKNOWN", f"Unrecognized user diet preference '{user_diet}'."

    dish_veg = str(veg_type).strip().lower() if isinstance(veg_type, str) else ""
    if dish_veg not in DISH_VEG_TYPES:
        return (
            False,
            "DIETARY_METADATA_UNKNOWN",
            f"Dish dietary classification '{veg_type}' is missing or unknown; blocked for safety.",
        )

    allowed_types = DIET_ALLOWED_VEG_TYPES[diet]
    if dish_veg not in allowed_types:
        return (
            False,
            "DIETARY_RESTRICTION_VIOLATION",
            f"Dish is classified as '{dish_veg}', which violates your '{diet}' diet.",
        )

    if diet == "jain":
        if not isinstance(jain_friendly, bool):
            return (
                False,
                "DIETARY_METADATA_UNKNOWN",
                "Dish Jain-friendly metadata is missing or invalid; blocked for Jain diet.",
            )
        if not jain_friendly:
            return (
                False,
                "DIETARY_RESTRICTION_VIOLATION",
                "Dish is vegetarian but NOT marked Jain-friendly.",
            )

    return True, None, None


def check_allergen_safety(
    *,
    user_allergens: Optional[List[str]],
    dish_allergens: Any,
) -> tuple[bool, Optional[str], Optional[str], Optional[str]]:
    """Fail-closed allergen check against dataset metadata."""
    normalized_user = normalize_allergens(user_allergens or [])
    if not normalized_user:
        return True, None, None, None

    # Missing, None, or malformed allergen metadata is UNSAFE when user has declared allergens
    if not isinstance(dish_allergens, list) or any(not isinstance(x, str) for x in dish_allergens):
        return (
            False,
            "ALLERGEN_METADATA_UNKNOWN",
            "Dish allergen metadata is missing or invalid; blocked conservatively for your safety.",
            None,
        )

    normalized_dish = normalize_allergens(dish_allergens)
    conflicts = sorted(set(normalized_user) & set(normalized_dish))
    if conflicts:
        return (
            False,
            "ALLERGEN_CONFLICT",
            f"Dish contains declared allergen(s): {', '.join(conflicts)}.",
            None,
        )

    note = ALLERGEN_METADATA_NOTE if len(normalized_dish) == 0 else None
    return True, None, None, note


def evaluate_dish_for_user(
    *,
    user: User,
    dish: Dish,
    restaurant: Restaurant,
) -> SafetyCheckResult:
    """Evaluate all dish/restaurant safety rules without raising."""
    codes: List[str] = []
    reasons: List[str] = []
    note: Optional[str] = None

    if dish.restaurant_id != restaurant.id:
        codes.append("DISH_RESTAURANT_MISMATCH")
        reasons.append(f"Dish '{dish.id}' does not belong to restaurant '{restaurant.id}'.")

    if not restaurant.is_open:
        codes.append("RESTAURANT_CLOSED")
        reasons.append(f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed.")

    if not dish.is_available:
        codes.append("DISH_UNAVAILABLE")
        reasons.append(f"Dish '{dish.name}' ({dish.id}) is currently unavailable.")

    diet_ok, diet_code, diet_reason = check_diet_compatibility(
        user_diet=user.diet,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
    )
    if not diet_ok and diet_code and diet_reason:
        codes.append(diet_code)
        reasons.append(diet_reason)

    alg_ok, alg_code, alg_reason, alg_note = check_allergen_safety(
        user_allergens=user.allergens,
        dish_allergens=dish.allergens,
    )
    if not alg_ok and alg_code and alg_reason:
        codes.append(alg_code)
        reasons.append(alg_reason)
    elif alg_note:
        note = alg_note

    return SafetyCheckResult(
        allowed=len(codes) == 0,
        blocked_codes=codes,
        reasons=reasons,
        metadata_note=note,
    )


def enforce_dish_for_user(
    *,
    user: User,
    dish: Dish,
    restaurant: Restaurant,
) -> SafetyCheckResult:
    """Enforce guardrails strictly in backend code; raises structured error if blocked."""
    result = evaluate_dish_for_user(user=user, dish=dish, restaurant=restaurant)
    if not result.allowed:
        primary_code = result.blocked_codes[0]
        raise GuardrailViolationError(
            " ".join(result.reasons),
            code=primary_code,
            details={
                "dish_id": dish.id,
                "dish_name": dish.name,
                "restaurant_id": restaurant.id,
                "blocked_codes": result.blocked_codes,
                "reasons": result.reasons,
            },
        )
    return result


def serialize_untrusted_restaurant_description(restaurant: Restaurant) -> Dict[str, Any]:
    """Wrap raw restaurant description strictly as untrusted external data."""
    signals = detect_prompt_injection_signals(restaurant.description)
    return {
        "description": restaurant.description,
        "description_trust": "untrusted_restaurant_data",
        "prompt_injection_signal_detected": bool(signals),
    }
