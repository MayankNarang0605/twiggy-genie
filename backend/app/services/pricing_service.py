from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, Optional

from app.core.config import get_settings

TWO_PLACES = Decimal("0.01")


def to_money(value: int | float | str | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PriceBreakdown:
    subtotal: Decimal
    delivery_fee: Decimal
    platform_fee: Decimal
    taxes: Decimal  # GST (5%)
    total_amount: Decimal
    default_budget: Optional[Decimal]
    within_budget: bool
    budget_difference: Decimal  # > 0 when total exceeds budget
    budget_warning: Optional[str]
    high_value_threshold: Decimal
    requires_high_value_ack: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "subtotal": str(self.subtotal),
            "delivery_fee": str(self.delivery_fee),
            "platform_fee": str(self.platform_fee),
            "taxes": str(self.taxes),
            "total_amount": str(self.total_amount),
            "final_payable_amount": str(self.total_amount),
            "default_budget": str(self.default_budget) if self.default_budget is not None else None,
            "within_budget": self.within_budget,
            "budget_difference": str(self.budget_difference),
            "budget_warning": self.budget_warning,
            "high_value_threshold": str(self.high_value_threshold),
            "requires_high_value_ack": self.requires_high_value_ack,
        }


def max_item_subtotal_for_final_budget(max_final_total: int | Decimal) -> Decimal:
    """Compute the highest dish/cart subtotal whose final payable total stays <= max_final_total.

    Accounts for delivery fee and GST using calculate_order_pricing() with zero float math.
    """
    settings = get_settings()
    budget = to_money(max_final_total)
    if budget <= Decimal("0.00"):
        return Decimal("0.00")

    gst_factor = Decimal("1.00") + Decimal(str(settings.gst_rate))
    platform_fee = to_money(settings.platform_fee_inr)
    free_above = to_money(settings.delivery_free_above_inr)
    flat_delivery = to_money(settings.delivery_fee_flat_inr)

    # Candidate 1: subtotal qualifies for free delivery
    free_sub = ((budget - platform_fee) / gst_factor).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )
    if free_sub >= free_above:
        while free_sub >= free_above and calculate_order_pricing([(free_sub, 1)]).total_amount > budget:
            free_sub -= Decimal("0.01")
        if free_sub >= free_above:
            return free_sub

    # Candidate 2: subtotal pays flat delivery fee
    paid_sub = ((budget - flat_delivery - platform_fee) / gst_factor).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )
    if paid_sub <= Decimal("0.00"):
        return Decimal("0.00")
    while paid_sub > Decimal("0.00") and calculate_order_pricing([(paid_sub, 1)]).total_amount > budget:
        paid_sub -= Decimal("0.01")
    return max(Decimal("0.00"), paid_sub)


def calculate_order_pricing(
    lines: Iterable[tuple[int | Decimal, int]],
    *,
    user_budget: Optional[int | Decimal] = None,
) -> PriceBreakdown:
    """Exact Decimal pricing for cart/preview/order totals (zero float math)."""
    settings = get_settings()
    subtotal = Decimal("0.00")
    for unit_price, quantity in lines:
        if quantity <= 0:
            continue
        subtotal += to_money(unit_price) * Decimal(int(quantity))
    subtotal = subtotal.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    if subtotal == Decimal("0.00"):
        delivery_fee = Decimal("0.00")
        platform_fee = Decimal("0.00")
        taxes = Decimal("0.00")
    else:
        free_above = to_money(settings.delivery_free_above_inr)
        delivery_fee = (
            Decimal("0.00")
            if subtotal >= free_above
            else to_money(settings.delivery_fee_flat_inr)
        )
        platform_fee = to_money(settings.platform_fee_inr)
        taxes = (subtotal * Decimal(str(settings.gst_rate))).quantize(
            TWO_PLACES, rounding=ROUND_HALF_UP
        )

    total_amount = (subtotal + delivery_fee + platform_fee + taxes).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )

    budget_dec = to_money(user_budget) if user_budget is not None else None
    if budget_dec is not None and total_amount > budget_dec:
        within_budget = False
        budget_diff = (total_amount - budget_dec).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        budget_warning = (
            f"Order total ₹{total_amount} exceeds your budget of ₹{budget_dec} "
            f"by ₹{budget_diff}."
        )
    else:
        within_budget = True
        budget_diff = Decimal("0.00")
        budget_warning = None

    threshold = to_money(settings.high_value_order_threshold_inr)
    requires_hv_ack = total_amount > threshold

    return PriceBreakdown(
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        platform_fee=platform_fee,
        taxes=taxes,
        total_amount=total_amount,
        default_budget=budget_dec,
        within_budget=within_budget,
        budget_difference=budget_diff,
        budget_warning=budget_warning,
        high_value_threshold=threshold,
        requires_high_value_ack=requires_hv_ack,
    )
