import { expect, test } from "@playwright/test";

test.describe("Twiggy Genie — Core Auth & Workspace E2E", () => {
  test("unauthenticated root redirects to /login", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();
  });

  test("register, navigate workspace, check cart/orders tabs, profile, and logout", async ({
    page,
  }) => {
    const email = `e2e_${Date.now()}@example.com`;
    await page.goto("/register");

    await page.getByPlaceholder("Aarav Sharma").fill("E2E Tester");
    await page.getByPlaceholder("you@example.com").fill(email);
    await page.getByPlaceholder("Minimum 6 characters").fill("StrongPass123!");
    await page.getByRole("button", { name: /create account/i }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText(/what are you craving/i)).toBeVisible();
    await expect(page.getByRole("button", { name: "Cart", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Orders", exact: true })).toBeVisible();

    // Switch to Orders tab and back to Cart
    await page.getByRole("button", { name: "Orders", exact: true }).click();
    await expect(page.getByText(/no orders yet/i)).toBeVisible();
    await page.getByRole("button", { name: "Cart", exact: true }).click();
    await expect(page.getByText(/your cart is empty/i)).toBeVisible();

    // Profile link works
    await page.getByRole("link", { name: /e2e tester/i }).click();
    await expect(page).toHaveURL(/\/profile$/);
    await expect(
      page.getByRole("heading", { name: /preferences & safety profile/i })
    ).toBeVisible();
    await page.getByRole("link", { name: /back to genie/i }).click();
    await expect(page).toHaveURL(/\/$/);

    // Ensure no JWT leaked into localStorage/sessionStorage
    const storedKeys = await page.evaluate(() => [
      ...Object.keys(window.localStorage),
      ...Object.keys(window.sessionStorage),
    ]);
    expect(storedKeys.join(",")).not.toMatch(/token|jwt|session|secret/i);

    // Sign out clears HttpOnly cookie session
    await page.getByRole("button", { name: /sign out/i }).click();
    await expect(page).toHaveURL(/\/login$/);
    await page.goto("/");
    await expect(page).toHaveURL(/\/login$/);
  });
});
