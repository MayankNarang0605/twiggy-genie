from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class AddCartItemRequest(BaseModel):
    # Extra fields forbidden so callers cannot sneak in user_id or client-supplied unit_price!
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)


class UpdateCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=1, le=50)


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=1, max_length=128)
    high_value_acknowledged: StrictBool = Field(default=False)


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="Cancelled by user.", max_length=255)


class AdvanceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_status: Optional[str] = Field(default=None, max_length=24)
    note: Optional[str] = Field(default=None, max_length=255)
