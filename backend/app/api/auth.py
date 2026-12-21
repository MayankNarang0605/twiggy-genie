from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import extract_bearer_token, get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    RegisterRequest,
    UpdateProfileRequest,
    UserProfileResponse,
)
from app.services.auth_service import (
    create_eval_user_and_token,
    login_user,
    register_user,
    revoke_bearer_token,
    update_user_profile,
)

router = APIRouter(prefix="/api", tags=["auth & profile"])


@router.post("/auth/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user, token = register_user(db, payload)
    return AuthResponse(token=token, user=UserProfileResponse.model_validate(user))


@router.post("/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user, token = login_user(db, payload)
    return AuthResponse(token=token, user=UserProfileResponse.model_validate(user))


@router.get("/auth/me", response_model=UserProfileResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)


@router.post("/auth/logout")
def logout(
    token: str = Depends(extract_bearer_token),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    revoke_bearer_token(db, token)
    return {"status": "logged_out"}


@router.post("/eval/token", response_model=EvalTokenResponse)
def issue_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    """Exact competition contract: creates a fresh isolated user and returns {"token": "..."}."""
    _user, token = create_eval_user_and_token(db, payload)
    return EvalTokenResponse(token=token)


@router.get("/profile", response_model=UserProfileResponse)
def get_profile(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)


@router.put("/profile", response_model=UserProfileResponse)
def put_profile(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    updated = update_user_profile(db, current_user, payload)
    return UserProfileResponse.model_validate(updated)


@router.patch("/profile", response_model=UserProfileResponse)
def patch_profile(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    updated = update_user_profile(db, current_user, payload)
    return UserProfileResponse.model_validate(updated)
