"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  LogOut,
  Menu,
  MessageSquarePlus,
  Package,
  Send,
  ShoppingBag,
  Sparkles,
  User,
  X,
} from "lucide-react";
import type {
  CartData,
  ChatMessage,
  ConversationSummary,
  OrderData,
  OrderPreviewData,
  ToolCallTrace,
  UserProfile,
} from "@/lib/types";
import { CartPanel } from "./CartPanel";
import { OrdersPanel } from "./OrdersPanel";
import { ToolTracePanel } from "./ToolTracePanel";

const STARTER_PROMPTS = [
  "Find vegetarian food under ₹300.",
  "Suggest something spicy without peanuts.",
  "Find food that arrives within 30 minutes.",
  "Show my current cart.",
];

interface Props {
  initialUser: UserProfile;
}

export function GenieWorkspace({ initialUser }: Props) {
  const router = useRouter();
  const [user] = useState<UserProfile>(initialUser);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [cart, setCart] = useState<CartData | null>(null);
  const [orders, setOrders] = useState<OrderData[]>([]);
  const [pendingPreview, setPendingPreview] = useState<OrderPreviewData | null>(null);
  const [rightTab, setRightTab] = useState<"cart" | "orders">("cart");
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [orderBusy, setOrderBusy] = useState<string | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, streaming]);

  const refreshCart = useCallback(async () => {
    const res = await fetch("/api/agent/cart", { cache: "no-store" });
    if (res.ok) setCart(await res.json());
  }, []);

  const refreshOrders = useCallback(async () => {
    const res = await fetch("/api/agent/orders", { cache: "no-store" });
    if (res.ok) setOrders(await res.json());
  }, []);

  const refreshConversations = useCallback(async () => {
    const res = await fetch("/api/agent/conversations", { cache: "no-store" });
    if (res.ok) {
      const list: ConversationSummary[] = await res.json();
      setConversations(list);
      return list;
    }
    return [];
  }, []);

  const loadConversation = useCallback(async (id: string) => {
    setBannerError(null);
    const res = await fetch(`/api/agent/conversations/${encodeURIComponent(id)}`, {
      cache: "no-store",
    });
    if (!res.ok) return;
    const data = await res.json();
    setActiveConvId(data.id);
    setMessages(data.messages || []);
    setPendingPreview(data.context_json?.pending_preview?.preview || null);
    setSidebarOpen(false);
  }, []);

  useEffect(() => {
    (async () => {
      const [list] = await Promise.all([
        refreshConversations(),
        refreshCart(),
        refreshOrders(),
      ]);
      if (list.length > 0) {
        await loadConversation(list[0].id);
      }
    })();
  }, [refreshConversations, refreshCart, refreshOrders, loadConversation]);

  const createNewChat = useCallback(async (): Promise<string | null> => {
    setBannerError(null);
    const res = await fetch("/api/agent/conversations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: "New Order Chat" }),
    });
    if (!res.ok) {
      setBannerError("Could not create a new conversation.");
      return null;
    }
    const conv: ConversationSummary = await res.json();
    setActiveConvId(conv.id);
    setMessages([]);
    setPendingPreview(null);
    setSidebarOpen(false);
    await refreshConversations();
    return conv.id;
  }, [refreshConversations]);

  const sendMessage = useCallback(
    async (text: string, opts?: { highValueAck?: boolean }) => {
      const trimmed = text.trim();
      if (!trimmed || streaming) return;
      setBannerError(null);

      let convId = activeConvId;
      if (!convId) {
        convId = await createNewChat();
        if (!convId) return;
      }

      const tempUserId = `u-${Date.now()}`;
      const tempAsstId = `a-${Date.now() + 1}`;
      setMessages((prev) => [
        ...prev,
        {
          id: tempUserId,
          role: "user",
          content: trimmed,
          created_at: new Date().toISOString(),
        },
        {
          id: tempAsstId,
          role: "assistant",
          content: "",
          tool_calls_json: [],
          created_at: new Date().toISOString(),
        },
      ]);
      setInput("");
      setStreaming(true);

      const runningTraces: ToolCallTrace[] = [];

      try {
        const res = await fetch("/api/agent/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            conversation_id: convId,
            message: trimmed,
            high_value_acknowledged: Boolean(opts?.highValueAck),
          }),
        });

        if (!res.ok || !res.body) {
          throw new Error(`Stream error (${res.status})`);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() ?? "";

          for (const frame of frames) {
            const line = frame
              .split("\n")
              .find((l) => l.startsWith("data: "));
            if (!line) continue;
            const evt = JSON.parse(line.slice(6));

            if (evt.type === "tool_start") {
              runningTraces.push({
                tool: evt.tool,
                arguments: evt.arguments,
                summary: evt.message,
                status: "running",
              });
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId
                    ? { ...m, tool_calls_json: [...runningTraces] }
                    : m
                )
              );
            } else if (evt.type === "tool_result") {
              const idx = [...runningTraces]
                .reverse()
                .findIndex((t) => t.tool === evt.tool && t.status === "running");
              const realIdx =
                idx === -1 ? -1 : runningTraces.length - 1 - idx;
              const updated: ToolCallTrace = {
                tool: evt.tool,
                ok: evt.ok,
                code: evt.code,
                duration_ms: evt.duration_ms,
                summary: evt.summary,
                status: evt.ok ? "done" : "error",
              };
              if (realIdx >= 0) runningTraces[realIdx] = updated;
              else runningTraces.push(updated);
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId
                    ? { ...m, tool_calls_json: [...runningTraces] }
                    : m
                )
              );
            } else if (evt.type === "assistant_delta") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId
                    ? { ...m, content: m.content + evt.delta }
                    : m
                )
              );
            } else if (evt.type === "clarification") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId ? { ...m, isClarification: true } : m
                )
              );
            } else if (evt.type === "cart_update") {
              setCart(evt.cart);
              if (evt.cart?.items?.length > 0) {
                setRightTab("cart");
              }
            } else if (evt.type === "order_preview") {
              setPendingPreview(evt.preview);
              setRightTab("cart");
            } else if (evt.type === "order_placed") {
              setPendingPreview(null);
              setRightTab("orders");
              refreshOrders();
              refreshCart();
            } else if (evt.type === "error") {
              setBannerError(evt.message || "An error occurred.");
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId ? { ...m, isError: true } : m
                )
              );
            } else if (evt.type === "message_complete") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId
                    ? {
                        ...m,
                        id: evt.message_id || tempAsstId,
                        content: evt.content || m.content,
                        tool_calls_json: evt.tool_calls || runningTraces,
                        latency_ms: evt.latency_ms,
                      }
                    : m
                )
              );
              setPendingPreview(evt.pending_preview ?? null);
              refreshConversations();
            }
          }
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to stream reply.";
        setBannerError(msg);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === tempAsstId
              ? {
                  ...m,
                  content: m.content || `Could not complete request: ${msg}`,
                  isError: true,
                }
              : m
          )
        );
      } finally {
        setStreaming(false);
      }
    },
    [activeConvId, createNewChat, refreshCart, refreshConversations, refreshOrders, streaming]
  );

  const handleRequestPreview = async () => {
    setBannerError(null);
    setOrderBusy("preview");
    try {
      const res = await fetch("/api/orders/preview", { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        setBannerError(data.error || "Could not prepare order preview.");
        return;
      }
      setPendingPreview(data);
    } finally {
      setOrderBusy(null);
    }
  };

  const handleConfirmOrder = (highValueAck: boolean) => {
    const approvalText = highValueAck
      ? "Yes, I explicitly acknowledge the high-value total and confirm placing this order."
      : "Yes, please place the order.";
    void sendMessage(approvalText, { highValueAck });
  };

  const handleCancelOrder = async (orderNumber: string) => {
    setOrderBusy(orderNumber);
    try {
      const res = await fetch(`/api/orders/${encodeURIComponent(orderNumber)}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "Cancelled by user from web app." }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setBannerError(data.error || "Could not cancel order.");
      }
      await refreshOrders();
    } finally {
      setOrderBusy(null);
    }
  };

  const handleAdvanceOrder = async (orderNumber: string) => {
    setOrderBusy(orderNumber);
    try {
      const res = await fetch(`/api/orders/${encodeURIComponent(orderNumber)}/advance`, {
        method: "POST",
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        setBannerError(data.error || "Could not advance order status.");
      }
      await refreshOrders();
    } finally {
      setOrderBusy(null);
    }
  };

  const handleSignOut = async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    router.push("/login");
    router.refresh();
  };

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      {/* Mobile Sidebar Overlay */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-20 bg-black/30 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Left Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-64 flex-col border-r border-stone-200 bg-white transition-transform lg:static lg:translate-x-0 ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between border-b border-stone-100 px-4 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-500 text-white shadow-sm">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-sm font-bold leading-none text-stone-900">
                Twiggy Genie
              </h1>
              <p className="mt-1 text-[10px] font-medium text-stone-400">
                Powered by MCP
              </p>
            </div>
          </div>
          <button
            type="button"
            className="rounded-lg p-1 text-stone-400 hover:bg-stone-100 lg:hidden"
            onClick={() => setSidebarOpen(false)}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-3">
          <button
            type="button"
            onClick={() => void createNewChat()}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-stone-900 px-3 py-2.5 text-xs font-semibold text-white transition hover:bg-stone-800"
          >
            <MessageSquarePlus className="h-4 w-4" />
            New Order Chat
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-3 pb-3">
          <p className="px-2 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
            Recent Chats
          </p>
          <div className="space-y-1">
            {conversations.length === 0 ? (
              <p className="px-2 py-2 text-xs text-stone-400">No chats yet</p>
            ) : (
              conversations.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => void loadConversation(c.id)}
                  className={`w-full truncate rounded-lg px-2.5 py-2 text-left text-xs transition ${
                    c.id === activeConvId
                      ? "bg-brand-50 font-semibold text-brand-700"
                      : "text-stone-600 hover:bg-stone-50"
                  }`}
                >
                  {c.title}
                </button>
              ))
            )}
          </div>
        </div>

        <div className="border-t border-stone-100 p-3">
          <Link
            href="/profile"
            className="flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs text-stone-700 hover:bg-stone-50"
          >
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-100 text-brand-700">
              <User className="h-4 w-4" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate font-semibold text-stone-900">
                {user.full_name}
              </p>
              <p className="truncate text-[10px] text-stone-500">
                {user.city} · {user.diet} · ₹{user.default_budget}
              </p>
            </div>
          </Link>
          <button
            type="button"
            onClick={() => void handleSignOut()}
            className="mt-1 flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs font-medium text-stone-500 hover:bg-stone-50 hover:text-stone-800"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </button>
        </div>
      </aside>

      {/* Center Chat Area */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-stone-200 bg-white px-4 py-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 lg:hidden"
              onClick={() => setSidebarOpen(true)}
            >
              <Menu className="h-5 w-5" />
            </button>
            <div>
              <h2 className="text-sm font-semibold text-stone-900">
                Ask Genie anything
              </h2>
              <p className="text-[11px] text-stone-500">
                {user.city} · Diet:{" "}
                <span className="font-medium text-stone-700">{user.diet}</span>
                {user.allergens.length > 0 && (
                  <>
                    {" "}
                    · No{" "}
                    <span className="font-medium text-amber-700">
                      {user.allergens.join(", ")}
                    </span>
                  </>
                )}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 md:hidden">
            <button
              type="button"
              onClick={() => setRightTab("cart")}
              className="relative rounded-lg bg-stone-100 px-2.5 py-1.5 text-xs font-medium text-stone-700"
            >
              <ShoppingBag className="inline h-3.5 w-3.5" />
              {cart && cart.item_count > 0 && (
                <span className="ml-1 rounded-full bg-brand-500 px-1.5 text-[10px] text-white">
                  {cart.item_count}
                </span>
              )}
            </button>
          </div>
        </header>

        {bannerError && (
          <div className="mx-4 mt-3 flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            <span>{bannerError}</span>
            <button
              type="button"
              onClick={() => setBannerError(null)}
              className="ml-2 text-amber-700 hover:text-amber-900"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-4 py-6">
          <div className="mx-auto max-w-2xl space-y-4">
            {messages.length === 0 ? (
              <div className="py-12 text-center">
                <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-100 text-brand-600">
                  <Sparkles className="h-7 w-7" />
                </div>
                <h3 className="mt-4 text-xl font-bold text-stone-900">
                  What are you craving, {user.full_name.split(" ")[0]}?
                </h3>
                <p className="mx-auto mt-1.5 max-w-md text-sm text-stone-500">
                  Tell me your budget, spice level, or delivery time. I check your
                  diet and allergens through real MCP tools and always ask before
                  placing an order.
                </p>

                <div className="mt-6 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      onClick={() => void sendMessage(prompt)}
                      className="rounded-xl border border-stone-200 bg-white px-4 py-3 text-left text-xs font-medium text-stone-700 shadow-sm transition hover:border-brand-300 hover:bg-brand-50/40"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg) => (
                <div
                  key={msg.id}
                  className={`flex ${
                    msg.role === "user" ? "justify-end" : "justify-start"
                  }`}
                >
                  <div
                    className={`max-w-[85%] ${
                      msg.role === "user" ? "" : "w-full max-w-[90%]"
                    }`}
                  >
                    {msg.role === "assistant" && msg.tool_calls_json && (
                      <ToolTracePanel traces={msg.tool_calls_json} />
                    )}
                    <div
                      className={`whitespace-pre-wrap rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                        msg.role === "user"
                          ? "bg-brand-500 text-white shadow-sm"
                          : msg.isError
                          ? "border border-amber-200 bg-amber-50 text-amber-900"
                          : msg.isClarification
                          ? "border border-brand-200 bg-brand-50/60 text-stone-900"
                          : "border border-stone-200 bg-white text-stone-800 shadow-sm"
                      }`}
                    >
                      {msg.content || (streaming && msg.role === "assistant" ? "Thinking…" : "")}
                    </div>
                  </div>
                </div>
              ))
            )}
            <div ref={chatEndRef} />
          </div>
        </div>

        {/* Sticky Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void sendMessage(input);
          }}
          className="border-t border-stone-200 bg-white px-4 py-3"
        >
          <div className="mx-auto flex max-w-2xl items-center gap-2 rounded-2xl border border-stone-200 bg-canvas px-3 py-2 focus-within:border-brand-500 focus-within:ring-2 focus-within:ring-brand-100">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={streaming}
              placeholder="e.g. Find something spicy under ₹300 arriving in 30 mins…"
              className="flex-1 bg-transparent text-sm text-stone-900 placeholder:text-stone-400 focus:outline-none disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={streaming || !input.trim()}
              className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-500 text-white transition hover:bg-brand-600 disabled:opacity-40"
              aria-label="Send message"
            >
              <Send className="h-4 w-4" />
            </button>
          </div>
        </form>
      </main>

      {/* Right Live Cart / Orders Panel */}
      <aside className="hidden w-80 flex-col border-l border-stone-200 bg-white md:flex xl:w-96">
        <div className="flex border-b border-stone-200">
          <button
            type="button"
            onClick={() => setRightTab("cart")}
            className={`flex flex-1 items-center justify-center gap-1.5 py-3 text-xs font-semibold transition ${
              rightTab === "cart"
                ? "border-b-2 border-brand-500 text-brand-600"
                : "text-stone-500 hover:text-stone-800"
            }`}
          >
            <ShoppingBag className="h-3.5 w-3.5" />
            Cart
            {cart && cart.item_count > 0 && (
              <span className="rounded-full bg-brand-100 px-1.5 py-0.5 text-[10px] font-bold text-brand-700">
                {cart.item_count}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setRightTab("orders")}
            className={`flex flex-1 items-center justify-center gap-1.5 py-3 text-xs font-semibold transition ${
              rightTab === "orders"
                ? "border-b-2 border-brand-500 text-brand-600"
                : "text-stone-500 hover:text-stone-800"
            }`}
          >
            <Package className="h-3.5 w-3.5" />
            Orders
            {orders.length > 0 && (
              <span className="rounded-full bg-stone-100 px-1.5 py-0.5 text-[10px] font-bold text-stone-700">
                {orders.length}
              </span>
            )}
          </button>
        </div>

        <div className="min-h-0 flex-1">
          {rightTab === "cart" ? (
            <CartPanel
              cart={cart}
              preview={pendingPreview}
              busy={streaming || orderBusy === "preview"}
              onRequestPreview={() => void handleRequestPreview()}
              onConfirmOrder={handleConfirmOrder}
            />
          ) : (
            <OrdersPanel
              orders={orders}
              busyId={orderBusy}
              onCancel={(n) => void handleCancelOrder(n)}
              onAdvance={(n) => void handleAdvanceOrder(n)}
            />
          )}
        </div>
      </aside>
    </div>
  );
}
