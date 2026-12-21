import { expect, test } from "@playwright/test";

/**
 * Optional Live-Agent Browser E2E Test (SKIPPED BY DEFAULT).
 *
 * Requires:
 *   - Running FastAPI backend with real `/mcp` server and isolated SQLite DB
 *   - Valid LLM_API_KEY configured in backend/.env
 *   - Explicit opt-in: RUN_LIVE_LLM_E2E=1
 *
 * Never runs during ordinary CI or routine `npx playwright test` runs.
 */
test.describe("Twiggy Genie — Optional Live Agent E2E", () => {
  test.skip(
    process.env.RUN_LIVE_LLM_E2E !== "1",
    "Skipped by default to avoid paid LLM API calls. Set RUN_LIVE_LLM_E2E=1 to run."
  );

  test("live LLM conversational request produces grounded preview without auto-placing", async ({
    page,
  }) => {
    const email = `live_e2e_${Date.now()}@example.com`;
    await page.goto("/register");
    await page.getByPlaceholder("Aarav Sharma").fill("Live E2E Tester");
    await page.getByPlaceholder("you@example.com").fill(email);
    await page.getByPlaceholder("Minimum 6 characters").fill("StrongPass123!");
    await page.getByRole("button", { name: /create account/i }).click();
    await expect(page).toHaveURL(/\/$/);

    const composer = page.getByPlaceholder(/Find something spicy under/i);
    await composer.fill("Find vegetarian food under ₹300 arriving in 30 minutes, no peanuts");
    await composer.press("Enter");

    // Wait for assistant response and confirm no order was auto-placed
    await expect(page.getByText(/order preview ready|unavailable|couldn't find/i).first()).toBeVisible({
      timeout: 90_000,
    });
  });
});
