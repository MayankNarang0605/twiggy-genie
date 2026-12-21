from __future__ import annotations

import json
from collections.abc import Callable
from contextvars import ContextVar

from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import extract_bearer_token
from app.core.database import SessionLocal
from app.core.errors import AuthenticationError
from app.services.auth_service import authenticate_bearer_token

# Request-scoped authenticated user ID resolved strictly from verified Bearer JWT
current_mcp_user_id: ContextVar[str | None] = ContextVar("current_mcp_user_id", default=None)

# Overridable session factory (defaults to production SessionLocal; tests inject SQLite factory)
_session_factory: Callable[[], Session] = SessionLocal


def set_mcp_session_factory(factory: Callable[[], Session]) -> None:
    global _session_factory
    _session_factory = factory


def get_mcp_session() -> Session:
    return _session_factory()


def get_authenticated_mcp_user_id() -> str:
    uid = current_mcp_user_id.get()
    if not uid:
        raise AuthenticationError("Authenticated MCP user context is missing.")
    return uid


async def _send_json_401(send: Send, message: str, code: str = "UNAUTHORIZED") -> None:
    body = json.dumps({"error": message, "code": code}).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"www-authenticate", b"Bearer"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class MCPBearerAuthMiddleware:
    """ASGI auth guard for /mcp reusing Day 1 JWT extraction & validation."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Allow CORS preflight cleanly
        if scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = {
            k.decode("latin1").lower(): v.decode("latin1")
            for k, v in scope.get("headers", [])
        }
        auth_header = headers.get("authorization")

        try:
            raw_token = extract_bearer_token(auth_header)
        except AuthenticationError as exc:
            await _send_json_401(send, exc.message, exc.code)
            return

        db = get_mcp_session()
        try:
            user = authenticate_bearer_token(db, raw_token)
            user_id = user.id
        except AuthenticationError as exc:
            await _send_json_401(send, exc.message, exc.code)
            return
        finally:
            db.close()

        token = current_mcp_user_id.set(user_id)
        try:
            await self.app(scope, receive, send)
        finally:
            current_mcp_user_id.reset(token)
