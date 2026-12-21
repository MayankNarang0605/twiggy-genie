from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List, Optional

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app.core.config import get_settings
from app.mcp.server import REQUIRED_MCP_TOOLS


class MCPClientError(Exception):
    def __init__(self, message: str, *, code: str = "MCP_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def resolve_mcp_url() -> str:
    settings = get_settings()
    if settings.mcp_internal_url and settings.mcp_internal_url.strip():
        return settings.mcp_internal_url.strip()
    port = os.getenv("PORT", "8000")
    return f"http://127.0.0.1:{port}{settings.mcp_server_path}"


def _unwrap_tool_result(result: Any) -> Dict[str, Any]:
    """Unwrap mcp 1.30 structuredContent or text content cleanly."""
    if getattr(result, "isError", False):
        text_parts = [
            getattr(c, "text", str(c)) for c in (getattr(result, "content", None) or [])
        ]
        return {
            "ok": False,
            "error": " ".join(text_parts).strip() or "MCP tool returned an error.",
            "code": "MCP_TOOL_ERROR",
        }

    sc = getattr(result, "structuredContent", None)
    if isinstance(sc, dict):
        if "result" in sc and isinstance(sc["result"], dict) and "ok" in sc["result"]:
            return sc["result"]
        return sc

    content_list = getattr(result, "content", None) or []
    if content_list:
        raw_text = getattr(content_list[0], "text", "")
        if isinstance(raw_text, str) and raw_text.strip():
            try:
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    return parsed
                return {"ok": True, "result": parsed}
            except ValueError:
                return {"ok": True, "text": raw_text}
    return {"ok": True}


class TwiggyMCPClient:
    """Official Python MCP SDK Streamable HTTP client authenticated per user."""

    def __init__(self, *, bearer_token: str, mcp_url: Optional[str] = None) -> None:
        if not bearer_token or not bearer_token.strip():
            raise MCPClientError("Bearer token required to connect to /mcp.", code="MCP_AUTH_MISSING")
        self.bearer_token = bearer_token.strip()
        self.mcp_url = (mcp_url or resolve_mcp_url()).strip()

    @asynccontextmanager
    async def open_session(self) -> AsyncIterator[ClientSession]:
        headers = {"Authorization": f"Bearer {self.bearer_token}"}
        try:
            async with streamablehttp_client(self.mcp_url, headers=headers) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session
        except MCPClientError:
            raise
        except Exception as exc:
            raise MCPClientError(
                f"Failed to connect to Twiggy MCP server: {type(exc).__name__}",
                code="MCP_UNAVAILABLE",
            ) from exc

    @staticmethod
    def to_openai_tools(mcp_tools: List[Any]) -> List[Dict[str, Any]]:
        """Convert discovered MCP tool definitions to OpenAI-compatible function schemas."""
        converted: List[Dict[str, Any]] = []
        allowed = set(REQUIRED_MCP_TOOLS)
        for tool in mcp_tools:
            if tool.name not in allowed:
                continue
            schema = tool.inputSchema if isinstance(tool.inputSchema, dict) else {"type": "object", "properties": {}}
            converted.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": (tool.description or "").strip(),
                        "parameters": schema,
                    },
                }
            )
        return converted

    @staticmethod
    async def execute_tool(
        session: ClientSession,
        *,
        name: str,
        arguments: Dict[str, Any],
    ) -> Dict[str, Any]:
        if name not in REQUIRED_MCP_TOOLS:
            return {
                "ok": False,
                "error": f"Tool '{name}' is not allowed.",
                "code": "TOOL_NOT_ALLOWED",
            }
        try:
            raw_result = await session.call_tool(name, arguments or {})
            return _unwrap_tool_result(raw_result)
        except Exception as exc:
            return {
                "ok": False,
                "error": f"MCP tool call '{name}' failed: {type(exc).__name__}",
                "code": "MCP_CALL_FAILED",
            }
