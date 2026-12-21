from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.agent import router as agent_router
from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.health import router as health_router
from app.api.orders import router as orders_router
from app.api.restaurants import router as restaurants_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.mcp.server import build_mcp_asgi_app, mcp_server


class _ExactMCPDispatchMiddleware:
    """Route /mcp and /mcp/ directly to the authenticated MCP Streamable HTTP app (no 307)."""

    def __init__(self, app: ASGIApp, mcp_app: ASGIApp, mcp_path: str = "/mcp") -> None:
        self.app = app
        self.mcp_app = mcp_app
        self.mcp_path = mcp_path.rstrip("/") or "/mcp"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path == self.mcp_path or path == f"{self.mcp_path}/":
                if path != self.mcp_path:
                    scope = dict(scope, path=self.mcp_path)
                await self.mcp_app(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    settings = get_settings()
    mcp_app = build_mcp_asgi_app()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mcp_server.session_manager.run():
            yield

    app = FastAPI(
        title=settings.app_name,
        version="0.3.0",
        description="Twiggy Genie Commerce API, Remote MCP Server & Genie Agent — India AI Open 2026",
        lifespan=lifespan,
    )

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.message, "code": exc.code, "details": exc.details},
        )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(restaurants_router)
    app.include_router(cart_router)
    app.include_router(orders_router)
    app.include_router(agent_router)

    # Dispatch exact /mcp cleanly; add CORS AFTER so CORSMiddleware is outermost
    app.add_middleware(_ExactMCPDispatchMiddleware, mcp_app=mcp_app, mcp_path=settings.mcp_server_path)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    return app


app = create_app()
