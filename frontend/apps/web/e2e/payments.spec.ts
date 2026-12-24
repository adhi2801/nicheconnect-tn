import { expect, test, type Page } from "@playwright/test";

// Payments, for both sides: who, how much and where each stands, in all five states (frontend.md section 14).
const MOCK = "http://localhost:8098";
const scenario = (body: object) => fetch(`${MOCK}/__scenario`, { method: "POST", body: JSON.stringify(body) });

test.beforeEach(async () => { await fetch(`${MOCK}/__reset`, { method: "POST", body: "{}" }); });

async function payments(page: Page, role: "Creator" | "Brand") {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: new RegExp(`^${role}`) }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page).toHaveURL(/\/app$/);
  await page.getByRole("link", { name: "Payments", exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Payments" })).toBeVisible();
}

for (const [role, column, other] of [["Creator", "Brand", "Trichy Tiffins"], ["Brand", "Creator", "Suresh Snaps"]] as const) {
  test(`a ${role.toLowerCase()} sees the other side, and a disputed payment says so`, async ({ page }) => {
    await payments(page, role);
    const table = page.getByRole("table", { name: "Payments" });
    await expect(table.getByRole("columnheader", { name: column, exact: true })).toBeVisible();
    await expect(table.getByRole("row", { name: new RegExp(other) })).toContainText("3 days late");
    await expect(table.getByRole("row", { name: new RegExp(other) })).toContainText("Dispute open");
    await expect(table.getByText("Dispute open")).toHaveCount(1); // the others have none
    await expect(page.getByText(/Showing your newest/)).toHaveCount(0);
  });
}

test("with no payments yet, it says when they start", async ({ page }) => {
  await scenario({ deals: "empty" });
  await payments(page, "Creator");
  await expect(page.getByText("No payments yet. They start once work is approved.")).toBeVisible();
});

test("when older payments exist, it says only the newest are shown", async ({ page }) => {
  await scenario({ manyPayments: true });
  await payments(page, "Brand");
  await expect(page.getByText("Showing your newest 4 payments.")).toBeVisible();
});

test("a failed load says so and the retry works; a later failure keeps the list and says it may be old", async ({ page }) => {
  await page.clock.install();
  await scenario({ payments: "error" });
  await payments(page, "Brand");
  await expect(page.getByRole("table")).toHaveCount(0);
  await scenario({});
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("table", { name: "Payments" })).toBeVisible();
  await scenario({ payments: "error" });
  await page.clock.fastForward(20_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByText("This may be out of date")).toBeVisible();
  await expect(page.getByRole("table", { name: "Payments" })).toBeVisible();
});

test("while they load the page says so, and a load that never ends turns into words", async ({ page }) => {
  await page.clock.install();
  await scenario({ payments: "hang" });
  await payments(page, "Brand");
  await expect(page.locator('#main [aria-busy="true"]')).toHaveAttribute("aria-label", "Loading");
  await page.clock.fastForward(40_000);
  await expect(page.getByText("Colyv took too long to answer. Try again in a moment.")).toBeVisible();
});

test("opened with no connection, it says so, and fills in once the connection is back", async ({ page }) => {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: /^Brand/ }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page.getByText(/things need you/)).toBeVisible();
  // The connection goes: the browser says so, and no call gets out.
  await page.route("**/api/**", (route) => route.abort("internetdisconnected"));
  await page.evaluate(() => { Object.defineProperty(navigator, "onLine", { value: false, configurable: true }); window.dispatchEvent(new Event("offline")); });
  await page.getByRole("link", { name: "Payments", exact: true }).first().click();
  await expect(page.getByText("You look to be offline. Check your connection and try again.")).toBeVisible();
  await page.unroute("**/api/**");
  await page.evaluate(() => { Object.defineProperty(navigator, "onLine", { value: true, configurable: true }); window.dispatchEvent(new Event("online")); });
  await expect(page.getByRole("table", { name: "Payments" })).toBeVisible();
});

test("a new account with no profile is sent to finish it", async ({ page }) => {
  await scenario({ profile: "missing", attention: "empty" });
  await payments(page, "Creator");
  await expect(page.getByText("Finish setting up your profile first.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
});

test("on a phone each payment is a card, and nothing scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await payments(page, "Brand");
  await expect(page.getByRole("listitem").filter({ hasText: "Combo meal reels" })).toContainText("Dispute open");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
