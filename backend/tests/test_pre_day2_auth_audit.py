from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import extract_bearer_token
from app.core.errors import AuthenticationError
from app.core.security import create_access_token, hash_token, utcnow
from app.models.user import AuthToken, User
from app.services.auth_service import authenticate_bearer_token


def test_mcp_shared_auth_resolves_both_login_and_eval_tokens(
    client: TestClient, db_session: Session
) -> None:
    # 1. Normal user login token
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "mcp_login@example.com",
            "password": "StrongPassword123!",
            "full_name": "MCP Login User",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "default_budget": 450,
        },
    )
    assert reg.status_code == 201
    login_token = reg.json()["token"]
    login_user_id = reg.json()["user"]["id"]

    # 2. Eval user token
    eval_resp = client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["dairy"], "city": "Mumbai", "budget": 500},
    )
    assert eval_resp.status_code == 200
    eval_token = eval_resp.json()["token"]

    # Shared helper used by future /mcp endpoint resolves exact isolated users
    resolved_login: User = authenticate_bearer_token(db_session, login_token)
    resolved_eval: User = authenticate_bearer_token(db_session, eval_token)
    assert resolved_login.id == login_user_id
    assert resolved_login.is_eval is False
    assert resolved_eval.id != resolved_login.id
    assert resolved_eval.is_eval is True
    assert resolved_eval.diet == "jain"
    assert resolved_eval.allergens == ["dairy"]


def test_expired_jwt_is_rejected(client: TestClient, db_session: Session) -> None:
    eval_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Delhi", "budget": 500},
    )
    assert eval_resp.status_code == 200
    valid_token = eval_resp.json()["token"]
    user = authenticate_bearer_token(db_session, valid_token)

    # Mint an already-expired JWT and register its hash in auth_tokens
    expired_jwt, _jti, expires_at = create_access_token(user_id=user.id, expires_minutes=-5)
    db_session.add(
        AuthToken(
            user_id=user.id,
            token_hash=hash_token(expired_jwt),
            label="eval",
            expires_at=expires_at,
        )
    )
    db_session.commit()

    with pytest.raises(AuthenticationError) as exc_info:
        authenticate_bearer_token(db_session, expired_jwt)
    assert exc_info.value.code == "TOKEN_EXPIRED"

    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_jwt}"})
    assert resp.status_code == 401


def test_db_expired_but_valid_signature_token_is_rejected(db_session: Session) -> None:
    reg_token, _jti, _exp = create_access_token(user_id="nonexistent-user", expires_minutes=60)
    db_session.add(
        AuthToken(
            user_id="nonexistent-user",
            token_hash=hash_token(reg_token),
            label="eval",
            expires_at=utcnow() - timedelta(seconds=1),
        )
    )
    # Use a real user instead so FK passes
    db_session.rollback()

    from app.models.user import User as UserModel
    from app.core.security import hash_password

    u = UserModel(
        email="db_expiry_check@twiggy.local",
        password_hash=hash_password("pw-123456"),
        full_name="Expiry Check",
        is_eval=True,
        city="Pune",
        diet="veg",
        allergens=[],
        default_budget=300,
    )
    db_session.add(u)
    db_session.flush()

    token, _jti, _exp = create_access_token(user_id=u.id, expires_minutes=60)
    db_session.add(
        AuthToken(
            user_id=u.id,
            token_hash=hash_token(token),
            label="eval",
            expires_at=utcnow() - timedelta(seconds=10),
        )
    )
    db_session.commit()

    with pytest.raises(AuthenticationError) as exc_info:
        authenticate_bearer_token(db_session, token)
    assert exc_info.value.code == "TOKEN_EXPIRED"


def test_revoked_and_tampered_tokens_rejected(client: TestClient) -> None:
    resp = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Hyderabad", "budget": 600},
    )
    token = resp.json()["token"]

    # Tampered signature
    bad_sig = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {bad_sig}"}).status_code == 401

    # Revoked via logout
    assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


@pytest.mark.parametrize(
    "header_value",
    [
        None,
        "",
        "Basic dXNlcjpwYXNz",
        "Bearer",
        "Bearer   ",
        "Token abc123",
    ],
)
def test_malformed_or_missing_bearer_headers_rejected(
    client: TestClient, header_value: str | None
) -> None:
    headers = {} if header_value is None else {"Authorization": header_value}
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    with pytest.raises(AuthenticationError):
        extract_bearer_token(header_value)


def test_cross_user_isolation_on_profile_and_logout(client: TestClient) -> None:
    t_a = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 300},
    ).json()["token"]
    t_b = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": ["shellfish"], "city": "Chennai", "budget": 900},
    ).json()["token"]

    # User A updates own profile; User B must remain completely unaffected
    upd_a = client.put(
        "/api/profile",
        headers={"Authorization": f"Bearer {t_a}"},
        json={"default_budget": 250, "allergens": ["dairy"]},
    )
    assert upd_a.status_code == 200

    prof_b = client.get("/api/profile", headers={"Authorization": f"Bearer {t_b}"})
    assert prof_b.status_code == 200
    assert prof_b.json()["diet"] == "nonveg"
    assert prof_b.json()["allergens"] == ["shellfish"]
    assert prof_b.json()["city"] == "Chennai"
    assert prof_b.json()["default_budget"] == 900

    # User A logging out does not affect User B
    assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {t_a}"}).status_code == 200
    assert client.get("/api/profile", headers={"Authorization": f"Bearer {t_a}"}).status_code == 401
    assert client.get("/api/profile", headers={"Authorization": f"Bearer {t_b}"}).status_code == 200
