from __future__ import annotations

from typing import Any, Dict

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "twiggy-genie-api"
    restaurants_count: int = 0
    dishes_count: int = 0


class ErrorResponse(BaseModel):
    error: str
    code: str
    details: Dict[str, Any] = Field(default_factory=dict)
