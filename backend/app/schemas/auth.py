from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.constants import normalize_allergens, normalize_city, normalize_diet


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(default="Twiggy User", min_length=1, max_length=120)
    city: str = Field(default="Bengaluru", min_length=1, max_length=80)
    address_text: str = Field(default="", max_length=400)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    diet: str = Field(default="veg")
    allergens: List[str] = Field(default_factory=list)
    default_budget: int = Field(default=500, ge=0, le=50000)

    @field_validator("diet")
    @classmethod
    def _validate_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _validate_allergens(cls, v: List[str]) -> List[str]:
        return normalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, v: str) -> str:
        cleaned = normalize_city(v)
        if not cleaned:
            raise ValueError("City cannot be empty.")
        return cleaned


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class EvalTokenRequest(BaseModel):
    """Exact competition contract for POST /api/eval/token."""

    diet: str = Field(..., description="veg | jain | eggetarian | nonveg")
    allergens: List[str] = Field(default_factory=list)
    city: str = Field(..., min_length=1, max_length=80)
    budget: int = Field(default=500, ge=0, le=50000)
    address_text: Optional[str] = Field(default=None, max_length=400)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)

    @field_validator("diet")
    @classmethod
    def _validate_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _validate_allergens(cls, v: List[str]) -> List[str]:
        return normalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _validate_city(cls, v: str) -> str:
        cleaned = normalize_city(v)
        if not cleaned:
            raise ValueError("City cannot be empty.")
        return cleaned


class EvalTokenResponse(BaseModel):
    token: str


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    is_eval: bool
    city: str
    address_text: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    diet: str
    allergens: List[str]
    default_budget: int
    created_at: datetime


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    city: Optional[str] = Field(default=None, min_length=1, max_length=80)
    address_text: Optional[str] = Field(default=None, max_length=400)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)
    diet: Optional[str] = Field(default=None)
    allergens: Optional[List[str]] = Field(default=None)
    default_budget: Optional[int] = Field(default=None, ge=0, le=50000)

    @field_validator("diet")
    @classmethod
    def _validate_diet(cls, v: Optional[str]) -> Optional[str]:
        return normalize_diet(v) if v is not None else None

    @field_validator("allergens")
    @classmethod
    def _validate_allergens(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        return normalize_allergens(v) if v is not None else None

    @field_validator("city")
    @classmethod
    def _validate_city(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = normalize_city(v)
        if not cleaned:
            raise ValueError("City cannot be empty.")
        return cleaned


class AuthResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    user: UserProfileResponse
