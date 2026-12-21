from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class AddCartItemRequest(BaseModel):
    # Extra fields forbidden so callers cannot sneak in user_id or client-supplied unit_price!
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)
    max_eta_minutes: Optional[int] = Field(default=None, ge=1, le=180)
    relax_eta: StrictBool = Field(default=False)


class UpdateCartItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=1, le=50)


class PreviewOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_eta_minutes: Optional[int] = Field(default=None, ge=1, le=180)
    relax_eta: StrictBool = Field(default=False)


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=1, max_length=128)
    high_value_acknowledged: StrictBool = Field(default=False)
    max_eta_minutes: Optional[int] = Field(default=None, ge=1, le=180)


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(default="Cancelled by user.", max_length=255)


class AdvanceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_status: Optional[str] = Field(default=None, max_length=24)
    note: Optional[str] = Field(default=None, max_length=255)
