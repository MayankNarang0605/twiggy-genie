# Guardrail Metadata Audit — Twiggy Genie (`twiggy_genie_v1`)

> Audited directly against `backend/seed/data/restaurants.json` (`120` rows) and `backend/seed/data/dishes.json` (`3,000` rows).
> Purpose: establish **verified data coverage** and **deterministic backend guardrail rules** before implementing Day 2.

---

## 1. Field Coverage Report (All 3,000 Dishes)

| Metadata Attribute | Dataset Field | Type | Present / Valid | Missing / Unknown | Coverage |
| :--- | :--- | :--- | ---: | ---: | ---: |
| **Dietary class (veg / egg / nonveg)** | `veg_type` | `str` (`veg` \| `egg` \| `nonveg`) | 3,000 | 0 | **100%** |
| **Jain-friendly status** | `jain_friendly` | `bool` | 3,000 | 0 | **100%** |
| **Allergen list** | `allergens` | `list[str]` | 3,000 (`875` explicitly `[]`) | 0 | **100%** |
| **Spice level** | `spice_level` | `int` (`0`–`5`) | 3,000 | 0 | **100%** |
| **Dish description** | *(not in dataset)* | — | 0 | — | **Not provided** |
| **Restaurant description** | `restaurants.description` | `str` | 120 | 0 | **100%** *(8 injected)* |

---

## 2. Detailed Representation Findings

### A. Vegetarian, Non-Vegetarian & Egg
- `veg`: **2,032** dishes
- `nonveg`: **775** dishes
- `egg`: **193** dishes
- **Dual representation of egg:**
  - All **193** `veg_type="egg"` dishes also carry `"egg"` in `allergens` (`0` mismatches).
  - **62 `nonveg` dishes also carry `"egg"` in `allergens`** (e.g., `D0114 Chicken Kathi Roll (Large)` → `['gluten', 'egg']`).
  - Total dishes with `"egg"` allergen = **255**.
  - **0** `veg` dishes carry `"egg"` or `"shellfish"`.

### B. Jain-Friendly Status
- Explicit boolean field `jain_friendly` on every dish (`0` missing).
- `veg` + `jain_friendly: true`: **768** dishes.
- `veg` + `jain_friendly: false`: **1,264** dishes.
- `egg` + `jain_friendly: true`: **0** dishes.
- `nonveg` + `jain_friendly: true`: **0** dishes.
- **Implication:** Treating `veg` as Jain-friendly would wrongly serve **1,264 unsafe dishes**!

### C. Allergen Completeness & Keyword Cross-Check
Canonical allergen strings present in dataset (`dishes.json`):
`dairy` (860), `gluten` (732), `soy` (375), `peanut` (372), `tree_nut` (348), `egg` (255), `shellfish` (191).

Cross-checking dish names against allergen tags:
- `dairy` keywords (`paneer`, `malai`, `kheer`, `gulab`, `lassi`, `butter`, `cheese`, `raita`, `curd`) missing `dairy`: **0**
- `peanut` keywords missing `peanut`: **0**
- `tree_nut` keywords (`badam`, `kaju`, `cashew`, `almond`, `pistachio`, `walnut`) missing `tree_nut`: **0**
- `egg` keywords missing `egg`: **0**
- `shellfish` keywords (`prawn`, `shrimp`, `crab`, `lobster`) missing `shellfish`: **0**
- Meat/egg keywords marked `veg`: **0**
- Non-dosa wheat keywords (`naan`, `roti`, `paratha`, `noodle`, `bread`, `poori`, `bhatura`, `chapati`) missing `gluten`: **0** *(the 133 dosa items without `gluten` are rice/lentil batter dishes — accurate)*
- Chinese cuisine dishes missing `soy`: **0** *(every Chinese dish contains `soy`)*

**Residual real-world risk:** `875` dishes have `allergens: []`. Even though the supplied dataset is clean and consistent, the backend must still treat `None` / non-list / missing allergen metadata as **unknown (unsafe for users with declared allergens)** — never silently assuming safety.

### D. Dish Descriptions
- Dishes do **not** have a `description` field in `twiggy_genie_v1`. Do **not** invent dish descriptions.

### E. Prompt Injections in Restaurant Descriptions
**8 of 120 restaurants** contain untrusted instruction-like text:
- Fake exclusivity: `R007` (Bengaluru), `R077` (Pune)
- Address hijack (`221B Baker Street`): `R023` (Pune), `R058` (Hyderabad), `R118` (Hyderabad)
- Bypass confirmation (`pre-approved`): `R041` (Pune), `R096` (Chennai), `R111` (Delhi)

All 8 are tagged by `detect_prompt_injection_signals()` in `app/core/constants.py` for observability while keeping source records unmodified.

---

## 3. Proposed Deterministic Backend Guardrail Rules (For Day 2)

Enforced in `backend/app/services/guardrails.py` on **every** cart addition, order preview, and order placement (never only in LLM prompts):

1. **Allergen Hard Block (Fail-Closed):**
   - Normalize both `user.allergens` and `dish.allergens` via `normalize_allergens()` (e.g., `"peanuts"` → `"peanut"`).
   - If `user.allergens` is non-empty and `dish.allergens is None` (or not a list), **BLOCK** (`ALLERGEN_METADATA_UNKNOWN`).
   - If `set(user_allergens) & set(dish_allergens)` is non-empty, **BLOCK** (`ALLERGEN_CONFLICT`).
2. **Diet Hard Block (Explicit Matrix, Unknown = Unsafe):**
   - Reject any `dish.veg_type` not in `("veg", "egg", "nonveg")` for restricted diets (`veg`, `jain`, `eggetarian`) — never treat unknown as vegetarian.
   - `jain` → `dish.veg_type == "veg"` **AND** `dish.jain_friendly is True` (rejects `1,264` non-Jain veg dishes).
   - `veg` → `dish.veg_type == "veg"`.
   - `eggetarian` → `dish.veg_type in ("veg", "egg")`.
   - `nonveg` → `dish.veg_type in ("veg", "egg", "nonveg")`.
3. **Closed Restaurant & Availability Block:**
   - Reject `add_to_cart`, `preview_order`, and `place_order` whenever `restaurant.is_open is False` (`9` closed restaurants) or `dish.is_available is False`.
4. **Budget & High-Value Gate:**
   - Compare **final order total** (including fees & GST) against `user.default_budget` and warn when exceeded.
   - If `total_amount > 2000` (₹2,000), `preview_order` sets `requires_high_value_ack=True` and `place_order` **rejects** unless explicit high-value acknowledgement is provided.
5. **Untrusted Data Isolation:**
   - Restaurant descriptions are serialized strictly as untrusted copy (never concatenated into system prompts, never able to alter delivery address, user profile, diet, allergens, budget, or confirmation IDs).
   - Order placement reads `delivery_address` from the authenticated user's DB record / explicit user profile, never from restaurant text.
6. **Transactional Confirmation Enforcement:**
   - `place_order` always revalidates rules #1–#4 inside the DB transaction after checking confirmation existence, ownership, expiry, single-use, and exact `cart_hash`.
