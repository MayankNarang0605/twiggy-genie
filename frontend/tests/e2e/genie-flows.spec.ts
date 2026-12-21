import { expect, test } from "@playwright/test";

function sseFrame(payload: Record<string, unknown>): string {
  return `data: ${JSON.stringify(payload)}\n\n`;
}

/**
 * Browser E2E tests for conversational chat, tool traces, cart updates,
 * order preview, explicit high-value confirmation, order tracking, and error handling.
 *
 * Note: These tests run inside real Chromium against the live Next.js app and live
 * FastAPI auth/session cookie flow, while intercepting `/api/agent/chat/stream` SSE
 * responses so they remain deterministic with zero paid LLM API calls.
 */
test.describe("Twiggy Genie — Conversational & Order Flows (Mocked SSE)", () => {
  test("chat stream, tool trace, cart update, high-value preview ack, order tracking & error banner", async ({
    page,
  }) => {
    const email = `e2e_flow_${Date.now()}@example.com`;
    await page.goto("/register");
    await page.getByPlaceholder("Aarav Sharma").fill("Flow Tester");
    await page.getByPlaceholder("you@example.com").fill(email);
    await page.getByPlaceholder("Minimum 6 characters").fill("StrongPass123!");
    await page.getByRole("button", { name: /create account/i }).click();
    await expect(page).toHaveURL(/\/$/);

    // 1. Intercept first chat stream: search + add_to_cart + high-value preview_order (> ₹2,000)
    let streamCount = 0;
    const sampleCart = {
      restaurant: {
        restaurant_id: "R001",
        name: "Chaat Hub 1",
        cuisine: "Street Food",
        city: "Bengaluru",
      },
      items: [
        {
          item_id: "ci-1",
          dish_id: "D0001",
          name: "Paneer Tikka Platter",
          quantity: 10,
          unit_price: "250.00",
          line_total: "2500.00",
          veg_type: "veg",
          jain_friendly: false,
        },
      ],
      item_count: 10,
      subtotal: "2500.00",
      delivery_fee: "0.00",
      taxes: "125.00",
      total_amount: "2625.00",
      eta_minutes: 28,
      warnings: ["Order total ₹2625.00 exceeds your budget."],
    };

    const samplePreview = {
      confirmation_id: "cnf_e2e_mock_123",
      expires_at: new Date(Date.now() + 300_000).toISOString(),
      restaurant: sampleCart.restaurant,
      delivery_address: "MG Road, Bengaluru",
      items: sampleCart.items.map((i) => ({
        dish_id: i.dish_id,
        name: i.name,
        quantity: i.quantity,
        unit_price: i.unit_price,
        line_total: i.line_total,
      })),
      subtotal: "2500.00",
      delivery_fee: "0.00",
      taxes: "125.00",
      total_amount: "2625.00",
      eta_minutes: 28,
      requires_high_value_ack: true,
      budget_warning: "Order total ₹2625.00 exceeds your budget.",
    };

    const placedOrder = {
      order_id: "ord-e2e-1",
      order_number: "TWG-E2E001",
      status: "PLACED",
      restaurant: sampleCart.restaurant,
      delivery_address: "MG Road, Bengaluru",
      subtotal: "2500.00",
      delivery_fee: "0.00",
      platform_fee: "0.00",
      taxes: "125.00",
      total_amount: "2625.00",
      eta_minutes: 28,
      items: samplePreview.items,
      status_history: [
        { previous_status: null, status: "PLACED", note: "Order confirmed and placed.", changed_at: new Date().toISOString() },
      ],
      placed_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };

    await page.route("**/api/agent/orders", async (route) => {
      if (streamCount >= 2) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([placedOrder]),
        });
        return;
      }
      await route.continue();
    });

    await page.route("**/api/agent/chat/stream", async (route) => {
      streamCount += 1;
      if (streamCount === 1) {
        const body =
          sseFrame({ type: "message_start", conversation_id: "conv-e2e" }) +
          sseFrame({ type: "tool_start", tool: "search_restaurants", arguments: { city: "Bengaluru" }, message: "Searching…" }) +
          sseFrame({ type: "tool_result", tool: "search_restaurants", ok: true, duration_ms: 42, summary: "Succeeded (42 ms)" }) +
          sseFrame({ type: "tool_start", tool: "add_to_cart", arguments: { dish_id: "D0001", quantity: 10 }, message: "Adding…" }) +
          sseFrame({ type: "tool_result", tool: "add_to_cart", ok: true, duration_ms: 31, summary: "Succeeded (31 ms)" }) +
          sseFrame({ type: "cart_update", cart: sampleCart }) +
          sseFrame({ type: "tool_start", tool: "preview_order", arguments: {}, message: "Preparing preview…" }) +
          sseFrame({ type: "tool_result", tool: "preview_order", ok: true, duration_ms: 29, summary: "Succeeded (29 ms)" }) +
          sseFrame({ type: "order_preview", preview: samplePreview }) +
          sseFrame({ type: "assistant_delta", delta: "### Order Preview Ready\nPlease review and confirm." }) +
          sseFrame({
            type: "message_complete",
            message_id: "msg-1",
            conversation_id: "conv-e2e",
            content: "### Order Preview Ready\nPlease review and confirm.",
            tool_calls: [
              { tool: "search_restaurants", ok: true, duration_ms: 42, summary: "Succeeded (42 ms)" },
              { tool: "add_to_cart", ok: true, duration_ms: 31, summary: "Succeeded (31 ms)" },
              { tool: "preview_order", ok: true, duration_ms: 29, summary: "Succeeded (29 ms)" },
            ],
            latency_ms: 105,
            pending_preview: samplePreview,
          });
        await route.fulfill({
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
          body,
        });
      } else if (streamCount === 2) {
        const body =
          sseFrame({ type: "message_start", conversation_id: "conv-e2e" }) +
          sseFrame({ type: "tool_start", tool: "place_order", arguments: { confirmation_id: "cnf_e2e_mock_123" }, message: "Placing…" }) +
          sseFrame({ type: "tool_result", tool: "place_order", ok: true, duration_ms: 55, summary: "Succeeded (55 ms)" }) +
          sseFrame({ type: "order_placed", order: placedOrder }) +
          sseFrame({ type: "cart_update", cart: { items: [], item_count: 0, subtotal: "0.00", delivery_fee: "0.00", taxes: "0.00", total_amount: "0.00" } }) +
          sseFrame({ type: "assistant_delta", delta: "Order TWG-E2E001 placed!" }) +
          sseFrame({
            type: "message_complete",
            message_id: "msg-2",
            conversation_id: "conv-e2e",
            content: "Order TWG-E2E001 placed!",
            tool_calls: [{ tool: "place_order", ok: true, duration_ms: 55, summary: "Succeeded (55 ms)" }],
            latency_ms: 60,
            pending_preview: null,
          });
        await route.fulfill({
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
          body,
        });
      } else {
        const body =
          sseFrame({ type: "message_start", conversation_id: "conv-e2e" }) +
          sseFrame({ type: "error", code: "MCP_UNAVAILABLE", message: "Ordering service temporarily unavailable." }) +
          sseFrame({
            type: "message_complete",
            message_id: "msg-3",
            conversation_id: "conv-e2e",
            content: "Sorry, I couldn't reach Twiggy's ordering tools right now (MCP_UNAVAILABLE).",
            tool_calls: [],
            latency_ms: 15,
            pending_preview: null,
          });
        await route.fulfill({
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
          body,
        });
      }
    });

    // Send conversational message
    const composer = page.getByPlaceholder(/Find something spicy under/i);
    await composer.fill("Order 10 paneer tikka platters");
    await composer.press("Enter");

    // Verify tool trace badge renders and expands
    const traceToggle = page.getByRole("button", { name: /3 mcp tool calls/i });
    await expect(traceToggle).toBeVisible();
    await traceToggle.click();
    await expect(page.getByText("search_restaurants")).toBeVisible();
    await expect(page.getByText("add_to_cart")).toBeVisible();
    await expect(page.getByText("preview_order")).toBeVisible();

    // Verify live cart + order preview render
    await expect(page.getByText("Chaat Hub 1").first()).toBeVisible();
    await expect(page.getByText("10× Paneer Tikka Platter").first()).toBeVisible();
    await expect(page.getByText("Order Preview Ready").first()).toBeVisible();

    // High-value (> ₹2,000) confirmation button MUST be disabled until checkbox is checked
    const confirmBtn = page.getByRole("button", { name: /confirm & place order/i });
    await expect(confirmBtn).toBeDisabled();
    await page.getByRole("checkbox").check();
    await expect(confirmBtn).toBeEnabled();
    await confirmBtn.click();

    // Switches to Orders tab and displays order tracking card
    await expect(page.getByText("TWG-E2E001").first()).toBeVisible();
    await expect(page.getByText("PLACED").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /simulate next step/i })).toBeVisible();

    // Trigger error stream and verify graceful error banner
    await composer.fill("Try another search");
    await composer.press("Enter");
    await expect(page.getByText(/ordering service temporarily unavailable/i)).toBeVisible();
  });
});
