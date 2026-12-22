from __future__ import annotations

import json
import re
import time
from typing import Any, AsyncIterator, Dict, List, Optional

from sqlalchemy.orm import Session

from app.agent.conversation import (
    append_message,
    build_bounded_llm_history,
    update_conversation_context,
)
from app.agent.llm_provider import (
    LLMProvider,
    LLMProviderError,
    OpenAICompatibleLLMProvider,
)
from app.agent.mcp_client import MCPClientError, TwiggyMCPClient
from app.agent.prompts import build_genie_system_prompt
from app.core.config import get_settings
from app.models.conversation import Conversation
from app.models.user import User
from app.services.cart_service import set_cart_max_eta
from app.services.eta_service import parse_eta_constraint_update

TOOL_START_MESSAGES: Dict[str, str] = {
    "search_restaurants": "Searching nearby restaurants…",
    "get_menu": "Checking restaurant menu & safety tags…",
    "add_to_cart": "Adding item to your cart…",
    "view_cart": "Checking your live cart…",
    "preview_order": "Preparing order preview & confirmation…",
    "place_order": "Placing your confirmed order…",
    "track_order": "Fetching live order status…",
    "cancel_order": "Cancelling your order…",
}


def format_sse(event: Dict[str, Any]) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


def _looks_like_clarification(text: str, tool_calls_made: List[Dict[str, Any]]) -> bool:
    stripped = (text or "").strip()
    return (
        bool(stripped)
        and "?" in stripped
        and len(tool_calls_made) == 0
        and len(stripped) < 420
    )


def _chunk_text(text: str, chunk_size: int = 28) -> List[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


def _sanitize_tool_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """Strip any accidental sensitive keys before sending tool traces to frontend."""
    blocked = {"authorization", "token", "bearer", "password", "secret"}
    return {k: v for k, v in (args or {}).items() if k.lower() not in blocked}


_FINAL_BUDGET_RE = re.compile(
    r"(?:under|below|within|max(?:imum)?|<=?|at\s+most)\s*(?:₹|rs\.?\s*|inr\s*)?(\d{2,5})\b(?!\s*(?:mins?|minutes?|m\b))",
    re.IGNORECASE,
)


def _extract_search_hints(text: str) -> tuple[Optional[int], Optional[int]]:
    """Extract optional (max_final_payable, min_spice) hints for constraint-aware ranking."""
    low = (text or "").lower()
    min_spice: Optional[int] = 3 if "spicy" in low and "less spicy" not in low and "not spicy" not in low else None
    max_final: Optional[int] = None
    m = _FINAL_BUDGET_RE.search(text or "")
    if m:
        val = int(m.group(1))
        if 50 <= val <= 50000:
            max_final = val
    return max_final, min_spice


_DISCOVERY_RE = re.compile(
    r"\b(?:suggest|show(?:\s+me)?|list|what(?:'s|\s+is|\s+are)?\s+available|what\s+.*?\bdishes\b|browse|options|recommend|explore|tell\s+me\s+about|which\s+restaurants)\b",
    re.IGNORECASE,
)
_TRANSACTIONAL_RE = re.compile(
    r"\b(?:order|get\s+me|get\s+it\s+for\s+me|buy|place|checkout|deliver|send\s+me|add\s+to\s+cart|for\s+two|for\s+\d+|i\s+want\s+to\s+order|make\s+it)\b",
    re.IGNORECASE,
)
_AMBIGUOUS_ONLY_RE = re.compile(
    r"^(?:something\s+(?:nice|good|tasty|yummy)|anything|surprise\s+me|hi|hello|hey|help)[.!?]*$",
    re.IGNORECASE,
)


def classify_user_intent(
    text: str,
    *,
    has_pending_preview: bool = False,
    has_history: bool = False,
) -> str:
    """Classify turn intent into 'discovery', 'transactional', or 'ambiguous' using full phrasing."""
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return "ambiguous"
    if _AMBIGUOUS_ONLY_RE.match(cleaned):
        return "ambiguous"
    if has_pending_preview:
        return "transactional"

    has_transactional = bool(_TRANSACTIONAL_RE.search(cleaned))
    has_discovery = bool(_DISCOVERY_RE.search(cleaned))

    # Explicit transactional phrasing ("I'd like to have X. Get it for me", "Get me X", "Order X") wins
    if has_transactional:
        return "transactional"
    if has_discovery:
        return "discovery"
    if not has_history and len(cleaned.split()) <= 2:
        return "ambiguous"
    return "transactional"


def _canonical_tool_dedup_key(tool_name: str, args: Dict[str, Any]) -> str:
    """Normalize equivalent tool calls (whitespace/case/None/offset=0) so repeats are skipped."""
    norm: Dict[str, Any] = {}
    for k, v in (args or {}).items():
        if v is None:
            continue
        if k == "offset" and v == 0:
            continue
        if isinstance(v, str):
            norm[k] = " ".join(v.strip().lower().split())
        else:
            norm[k] = v
    return f"{tool_name}:{json.dumps(norm, sort_keys=True, separators=(',', ':'))}"


def _format_order_preview_summary(preview: Dict[str, Any]) -> str:
    """Build a crisp, accurate user-facing preview summary directly from preview_order."""
    rest = preview.get("restaurant") or {}
    rest_name = rest.get("name") or "Selected restaurant"
    rest_meta = " · ".join(str(x) for x in (rest.get("cuisine"), rest.get("city")) if x)
    items = preview.get("items") or []
    eta = preview.get("eta_minutes")
    subtotal = preview.get("subtotal", "0.00")
    delivery_fee = preview.get("delivery_fee", "0.00")
    taxes = preview.get("taxes", "0.00")
    final_total = preview.get("final_payable_amount") or preview.get("total_amount", "0.00")
    delivery_label = "Free" if str(delivery_fee) in ("0", "0.0", "0.00") else f"₹{delivery_fee}"

    lines = [
        "### Order Preview Ready",
        f"**Restaurant:** {rest_name}" + (f" ({rest_meta})" if rest_meta else ""),
    ]
    if eta is not None:
        lines.append(f"**Estimated Delivery:** ~{eta} minutes")
    if preview.get("delivery_address"):
        lines.append(f"**Delivery Address:** {preview['delivery_address']}")

    lines.append("")
    lines.append("**Items:**")
    for item in items:
        qty = item.get("quantity", 1)
        name = item.get("name") or item.get("dish_id") or "Dish"
        line_total = item.get("line_total") or item.get("unit_price") or "0.00"
        lines.append(f"- {qty}× {name} — ₹{line_total}")

    lines.extend(
        [
            "",
            f"- **Subtotal:** ₹{subtotal}",
            f"- **Delivery Fee:** {delivery_label}",
            f"- **GST (5%):** ₹{taxes}",
            f"- **Final Payable Total:** ₹{final_total}",
        ]
    )

    if preview.get("budget_warning"):
        lines.append("")
        lines.append(f"**Budget Note:** {preview['budget_warning']}")

    lines.append("")
    if preview.get("requires_high_value_ack"):
        lines.append(
            f"This order exceeds ₹2,000.00 (₹{final_total}). "
            "Please check the high-value acknowledgement box and reply to explicitly confirm before I place this order."
        )
    else:
        lines.append(
            "No order has been placed yet. Please review the details above and reply **yes** "
            "(or click **Confirm & Place Order**) to place this order."
        )
    return "\n".join(lines)


async def run_genie_turn_stream(
    *,
    db: Session,
    user: User,
    conversation: Conversation,
    user_message: str,
    bearer_token: str,
    high_value_acknowledged: bool = False,
    llm_provider: Optional[LLMProvider] = None,
    mcp_client: Optional[TwiggyMCPClient] = None,
) -> AsyncIterator[str]:
    """Execute one Genie conversational turn over real /mcp Streamable HTTP and stream SSE."""
    settings = get_settings()
    provider = llm_provider or OpenAICompatibleLLMProvider()
    client = mcp_client or TwiggyMCPClient(bearer_token=bearer_token)

    started = time.perf_counter()
    total_tokens_in = 0
    total_tokens_out = 0
    total_cost_usd = 0.0
    total_retries = 0
    duplicate_tool_calls = 0
    zero_eligible_searches = 0
    tool_trace: List[Dict[str, Any]] = []
    seen_calls: set[str] = set()
    preview_called_this_turn = False
    hint_max_final, hint_min_spice = _extract_search_hints(user_message)
    latest_pending_preview: Optional[Dict[str, Any]] = (
        dict((conversation.context_json or {}).get("pending_preview") or {}) or None
    )
    earlier_turn_confirmation_id: Optional[str] = (
        str(latest_pending_preview["confirmation_id"])
        if latest_pending_preview and latest_pending_preview.get("confirmation_id")
        else None
    )
    active_max_eta: Optional[int] = (conversation.context_json or {}).get("max_eta_minutes")
    if isinstance(active_max_eta, bool) or not isinstance(active_max_eta, int):
        active_max_eta = None
    has_eta_update, parsed_eta = parse_eta_constraint_update(user_message)
    ctx_updates: Dict[str, Any] = {}
    if has_eta_update:
        active_max_eta = parsed_eta
        ctx_updates["max_eta_minutes"] = active_max_eta
        # Sync authoritative backend cart constraint (and invalidate stale confirmation if changed)
        set_cart_max_eta(db, user, max_eta_minutes=active_max_eta)
        if parsed_eta is None or (
            latest_pending_preview
            and isinstance((latest_pending_preview.get("preview") or {}).get("eta_minutes"), int)
            and latest_pending_preview["preview"]["eta_minutes"] > parsed_eta
        ):
            latest_pending_preview = None
            earlier_turn_confirmation_id = None
            ctx_updates["pending_preview"] = None
    final_text = ""

    yield format_sse(
        {
            "type": "message_start",
            "conversation_id": conversation.id,
        }
    )

    # Persist user message immediately so history stays consistent even if provider errors
    append_message(db, conversation, role="user", content=user_message.strip())
    update_conversation_context(db, conversation, updates=ctx_updates, auto_title=user_message)
    db.commit()
    db.refresh(conversation)

    turn_intent = classify_user_intent(
        user_message,
        has_pending_preview=latest_pending_preview is not None,
        has_history=len(conversation.messages or []) > 0,
    )
    llm_messages: List[Dict[str, Any]] = [
        {
            "role": "system",
            "content": build_genie_system_prompt(
                user,
                pending_preview=latest_pending_preview,
                max_eta_minutes=active_max_eta,
                turn_intent=turn_intent,
            ),
        }
    ]
    llm_messages.extend(
        build_bounded_llm_history(
            conversation, max_messages=settings.agent_max_history_messages
        )
    )

    try:
        async with client.open_session() as mcp_session:
            listed = await mcp_session.list_tools()
            tools = TwiggyMCPClient.to_openai_tools(list(listed.tools))

            max_iters = max(1, settings.agent_max_tool_iterations)
            for _step in range(max_iters):
                try:
                    llm_resp = await provider.generate(messages=llm_messages, tools=tools)
                except LLMProviderError as exc:
                    total_retries += exc.retries_used
                    yield format_sse(
                        {"type": "error", "code": exc.code, "message": exc.message}
                    )
                    final_text = f"Sorry, I couldn't complete that right now: {exc.message}"
                    break

                total_retries += getattr(llm_resp, "retries_used", 0)
                total_tokens_in += llm_resp.tokens_in
                total_tokens_out += llm_resp.tokens_out
                total_cost_usd += llm_resp.cost_usd

                if not llm_resp.tool_calls:
                    final_text = llm_resp.content or "How else can I help with your order?"
                    break

                # Append assistant tool-call message (preserve provider extra_content e.g. Gemini thought_signature)
                serialized_calls: List[Dict[str, Any]] = []
                for tc in llm_resp.tool_calls:
                    entry_tc: Dict[str, Any] = {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    if tc.extra_content is not None:
                        entry_tc["extra_content"] = tc.extra_content
                    serialized_calls.append(entry_tc)
                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": llm_resp.content or "",
                        "tool_calls": serialized_calls,
                    }
                )

                for tc in llm_resp.tool_calls:
                    args = dict(tc.arguments or {})
                    # Authoritative ETA propagation: LLM cannot silently drop or loosen active_max_eta
                    if active_max_eta is not None and tc.name in (
                        "search_restaurants",
                        "get_menu",
                        "add_to_cart",
                        "preview_order",
                        "place_order",
                    ):
                        raw_eta_arg = args.get("max_eta_minutes")
                        if isinstance(raw_eta_arg, int) and not isinstance(raw_eta_arg, bool):
                            args["max_eta_minutes"] = min(raw_eta_arg, active_max_eta)
                        else:
                            args["max_eta_minutes"] = active_max_eta

                    # Constraint-aware search hints (ranking & diagnostics only — never relaxes guardrails)
                    if tc.name == "search_restaurants":
                        if hint_max_final is not None and args.get("max_final_payable") is None:
                            args["max_final_payable"] = hint_max_final
                        if hint_min_spice is not None and args.get("min_spice") is None:
                            args["min_spice"] = hint_min_spice
                        if user.diet == "jain" and args.get("jain_only") is None:
                            args["jain_only"] = True
                        elif user.diet == "veg" and args.get("veg_only") is None:
                            args["veg_only"] = True

                    dedup_key = _canonical_tool_dedup_key(tc.name, args)
                    if dedup_key in seen_calls:
                        duplicate_tool_calls += 1
                        dup_result = {
                            "ok": False,
                            "code": "DUPLICATE_TOOL_CALL_SKIPPED",
                            "error": "Skipped equivalent duplicate tool call within the same turn.",
                        }
                        llm_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": json.dumps(dup_result),
                            }
                        )
                        continue
                    seen_calls.add(dedup_key)

                    # Hard code-level confirmation security BEFORE calling MCP place_order
                    if tc.name == "place_order":
                        if preview_called_this_turn or not earlier_turn_confirmation_id:
                            blocked = {
                                "ok": False,
                                "code": "CONFIRMATION_WAIT_REQUIRED",
                                "error": (
                                    "Cannot place an order without an active preview from an earlier "
                                    "turn and explicit user confirmation. Show the preview and ask first."
                                ),
                            }
                            tool_trace.append(
                                {
                                    "tool": tc.name,
                                    "arguments": _sanitize_tool_args(args),
                                    "ok": False,
                                    "code": blocked["code"],
                                    "duration_ms": 0,
                                    "summary": blocked["error"],
                                }
                            )
                            yield format_sse(
                                {
                                    "type": "tool_result",
                                    "tool": tc.name,
                                    "ok": False,
                                    "code": blocked["code"],
                                    "duration_ms": 0,
                                    "summary": blocked["error"],
                                }
                            )
                            llm_messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "name": tc.name,
                                    "content": json.dumps(blocked),
                                }
                            )
                            continue
                        # Always honor explicit UI checkbox/button acknowledgement for > ₹2,000
                        if high_value_acknowledged:
                            args["high_value_acknowledged"] = True

                    yield format_sse(
                        {
                            "type": "tool_start",
                            "tool": tc.name,
                            "arguments": _sanitize_tool_args(args),
                            "message": TOOL_START_MESSAGES.get(tc.name, f"Running {tc.name}…"),
                        }
                    )

                    t0 = time.perf_counter()
                    tool_result = await TwiggyMCPClient.execute_tool(
                        mcp_session, name=tc.name, arguments=args
                    )
                    dur_ms = int((time.perf_counter() - t0) * 1000)
                    ok = bool(tool_result.get("ok", False))
                    code = tool_result.get("code")
                    summary = (
                        f"Succeeded ({dur_ms} ms)"
                        if ok
                        else str(tool_result.get("error") or f"Blocked ({code})")
                    )

                    entry = {
                        "tool": tc.name,
                        "arguments": _sanitize_tool_args(args),
                        "ok": ok,
                        "code": code,
                        "duration_ms": dur_ms,
                        "summary": summary,
                    }
                    tool_trace.append(entry)

                    yield format_sse(
                        {
                            "type": "tool_result",
                            "tool": tc.name,
                            "ok": ok,
                            "code": code,
                            "duration_ms": dur_ms,
                            "summary": summary,
                        }
                    )

                    # Emit domain state SSE events so the live cart / preview / order panels stay synced
                    if ok and tc.name == "search_restaurants":
                        diag = tool_result.get("search_diagnostics") or {}
                        if diag.get("zero_eligible_dishes"):
                            zero_eligible_searches += 1
                    elif ok and tc.name in ("add_to_cart", "view_cart"):
                        yield format_sse({"type": "cart_update", "cart": tool_result})
                        if tc.name == "add_to_cart":
                            # Any cart mutation invalidates earlier preview confirmation
                            latest_pending_preview = None
                            earlier_turn_confirmation_id = None
                            update_conversation_context(
                                db, conversation, updates={"pending_preview": None}
                            )
                            db.commit()
                    elif ok and tc.name == "preview_order":
                        preview_called_this_turn = True
                        latest_pending_preview = {
                            "confirmation_id": tool_result.get("confirmation_id"),
                            "total_amount": tool_result.get("total_amount"),
                            "requires_high_value_ack": tool_result.get("requires_high_value_ack", False),
                            "expires_at": tool_result.get("expires_at"),
                            "preview": tool_result,
                        }
                        update_conversation_context(
                            db, conversation, updates={"pending_preview": latest_pending_preview}
                        )
                        db.commit()
                        yield format_sse({"type": "order_preview", "preview": tool_result})
                        llm_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": json.dumps(tool_result, default=str),
                            }
                        )
                        # Terminal user-facing milestone: return formatted preview immediately
                        # without another LLM call and without ever auto-placing the order.
                        final_text = _format_order_preview_summary(tool_result)
                        break
                    elif ok and tc.name == "place_order":
                        latest_pending_preview = None
                        earlier_turn_confirmation_id = None
                        active_max_eta = None
                        update_conversation_context(
                            db,
                            conversation,
                            updates={
                                "pending_preview": None,
                                "max_eta_minutes": None,
                                "last_order_number": tool_result.get("order_number"),
                            },
                        )
                        db.commit()
                        yield format_sse({"type": "order_placed", "order": tool_result})
                        yield format_sse({"type": "cart_update", "cart": {"items": [], "item_count": 0, "subtotal": "0.00", "delivery_fee": "0.00", "taxes": "0.00", "total_amount": "0.00"}})

                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": json.dumps(tool_result, default=str),
                        }
                    )
                if preview_called_this_turn and final_text:
                    break
            else:
                if not final_text:
                    final_text = (
                        "I reached the maximum number of steps for this turn. "
                        "Please review your cart or clarify what you'd like to do next."
                    )
    except MCPClientError as exc:
        yield format_sse({"type": "error", "code": exc.code, "message": exc.message})
        final_text = f"Sorry, I couldn't reach Twiggy's ordering tools right now ({exc.code})."

    # Stream assistant response cleanly in chunks
    if _looks_like_clarification(final_text, tool_trace):
        yield format_sse({"type": "clarification", "content": final_text})

    for chunk in _chunk_text(final_text):
        yield format_sse({"type": "assistant_delta", "delta": chunk})

    latency_ms = int((time.perf_counter() - started) * 1000)
    saved = append_message(
        db,
        conversation,
        role="assistant",
        content=final_text,
        tool_calls_json=tool_trace or None,
        latency_ms=latency_ms,
        tokens_in=total_tokens_in or None,
        tokens_out=total_tokens_out or None,
        cost_usd=round(total_cost_usd, 6) if total_cost_usd else None,
    )
    db.commit()

    yield format_sse(
        {
            "type": "message_complete",
            "message_id": saved.id,
            "conversation_id": conversation.id,
            "content": final_text,
            "tool_calls": tool_trace,
            "latency_ms": latency_ms,
            "tokens_in": total_tokens_in,
            "tokens_out": total_tokens_out,
            "cost_usd": round(total_cost_usd, 6),
            "llm_retries": total_retries,
            "duplicate_tool_calls": duplicate_tool_calls,
            "zero_eligible_searches": zero_eligible_searches,
            "pending_preview": latest_pending_preview.get("preview") if latest_pending_preview else None,
        }
    )
