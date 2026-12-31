import { expect, test, type Page } from "@playwright/test";

const MOCK = "http://localhost:8098";
const scenario = (body: object) => fetch(`${MOCK}/__scenario`, { method: "POST", body: JSON.stringify(body) });
const calls = async (): Promise<Record<string, number>> => (await (await fetch(`${MOCK}/__state`)).json()).calls;

test.beforeEach(async () => { await fetch(`${MOCK}/__reset`, { method: "POST", body: "{}" }); });

async function signIn(page: Page, role: "Creator" | "Brand" = "Creator") {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: new RegExp(`^${role}`) }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page).toHaveURL(/\/app$/);
}

test("a creator's Today greets by name and lists what needs them, most urgent first", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^Good (morning|afternoon|evening), Lakshmi Loves$/);
  await expect(page.getByText("Wednesday 28 October")).toBeVisible();
  await expect(page.getByText("7 things need you.")).toBeVisible();
  const rows = page.locator("#needs-you ul > li");
  await expect(rows).toHaveCount(5);
  await expect(rows.first()).toContainText("New sign-in on Chrome on Windows");
  await expect(rows.first()).toContainText("Security");
  await expect(rows.nth(1)).toContainText("Confirm you received the payment");
  await expect(rows.nth(1)).toContainText("Chennai Bakes · Diwali sweets reel");
  await expect(rows.nth(1)).toContainText("₹7,000");
  await expect(rows.nth(1)).toContainText("Due today");
  await expect(rows.nth(2)).toContainText("3 days late");
  await expect(rows.nth(1).getByRole("link", { name: "Check payment" })).toHaveAttribute("href", "/app/deals/m-1");
});

test("the rest of the list opens on request, and closes again", async ({ page }) => {
  await signIn(page);
  const rows = page.locator("#needs-you ul > li");
  await page.getByRole("button", { name: "Show all 7" }).click();
  await expect(rows).toHaveCount(7);
  await page.getByRole("button", { name: "Show fewer" }).click();
  await expect(rows).toHaveCount(5);
});

test("a brand sees its own navigation and handles as @handle", async ({ page }) => {
  await signIn(page, "Brand");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/Chennai Bakes$/);
  await expect(page.locator("#needs-you").getByText("3 new applications to review")).toBeVisible();
  await expect(page.getByText("3 new applications to review").first()).toBeVisible(); // and the hero card names the most urgent one
  await expect(page.locator("#needs-you").getByText("@priya.eats · Filter coffee tasting")).toBeVisible();
  await expect(page.getByRole("link", { name: "Campaigns" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Discover" })).toHaveCount(0);
});

test("payments show what each role acts on first, with late money called out", async ({ page }) => {
  await signIn(page);
  await expect(page.getByText("Waiting for you to confirm")).toBeVisible();
  await expect(page.getByText("₹6,500 is late")).toBeVisible();
  await expect(page.getByText("₹1,25,000").first()).toBeVisible(); // confirmed so far, Indian grouping
});

const NEVER = { totals: "denied", said: "never came", legend: "Said not to have arrived" } as const;
const LESS = { totals: "less", said: "came to less", legend: "Said to have come to less" } as const;
for (const [role, pill, { totals, said, legend }] of [
  ["Creator", "₹3,000 you say hasn't arrived", NEVER], ["Brand", "₹3,000 creators say hasn't arrived", NEVER],
  ["Creator", "₹3,000 you say came to less", LESS], ["Brand", "₹3,000 creators say came to less", LESS],
] as const) {
  test(`money the creator says ${said} is not shown as waiting, for a ${role.toLowerCase()}`, async ({ page }) => {
    await scenario({ totals });
    await signIn(page, role);
    await expect(page.getByText(pill)).toBeVisible();
    const gauge = page.getByRole("list").filter({ hasText: legend });
    await expect(gauge.getByRole("listitem").filter({ hasText: legend })).toContainText("₹3,000");
    await expect(gauge.getByRole("listitem").filter({ hasText: "Waiting to confirm" })).toContainText("₹4,000"); // of the ₹7,000 marked sent
    const card = page.getByText(pill).locator("xpath=ancestor::*[contains(., '₹4,000')][1]"); // the figure card the note sits on
    await expect(card).toContainText("1 payment"); // two were marked sent, one of them denied
  });
}

test("when nothing needs the person, Today says so calmly and points forward", async ({ page }) => {
  await scenario({ attention: "empty", totals: "zero" });
  await signIn(page);
  await expect(page.getByText("You are all caught up.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Nothing needs you right now" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Browse campaigns" }).first()).toHaveAttribute("href", "/app/discover");
  await expect(page.getByText("Nothing yet").first()).toBeVisible();
});

test("a new account is asked to finish its profile first", async ({ page }) => {
  await scenario({ profile: "missing", attention: "empty" });
  await signIn(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Welcome to Colyv"); // no name yet, and no placeholder left behind
  await expect(page.getByRole("heading", { name: "Finish setting up your profile" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Set up my profile" })).toHaveAttribute("href", "/app/onboarding");
  // Before a profile exists there are no payments to show and nothing is "all clear".
  // The page's own content, not the navigation, which always names Payments.
  const main = page.locator("#main");
  await expect(main.getByText("Nothing needs you right now")).toHaveCount(0);
  await expect(main.getByText("Payments")).toHaveCount(0);
  await expect(main.getByText("Waiting for you to confirm")).toHaveCount(0);
});

test("a failed load says what happened, offers a retry, and the retry works", async ({ page }) => {
  await scenario({ attention: "error" });
  await signIn(page);
  await expect(page.getByRole("alert").filter({ hasText: "We could not load Today" })).toBeVisible();
  await scenario({ attention: "items" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("7 things need you.")).toBeVisible();
});

test("a backend that never answers ends in words and a retry, not an endless skeleton", async ({ page }) => {
  await scenario({ attention: "hang" });
  await signIn(page);
  // The browser's time limit is 10 seconds (packages/api/src/time-limit.ts); the alert must follow it, not wait for ever.
  await expect(page.getByRole("alert").filter({ hasText: "Colyv took too long to answer" })).toBeVisible({ timeout: 15_000 });
  await scenario({ attention: "items" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("7 things need you.")).toBeVisible();
});

test("a name that never loads leaves a plain greeting and a retry, not an endless skeleton", async ({ page }) => {
  await scenario({ profile: "hang" });
  await signIn(page);
  await expect(page.getByText("Your name could not be loaded")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/^Good (morning|afternoon|evening)$/);
  await expect(page.getByText("7 things need you.")).toBeVisible();
  await scenario({ profile: "found" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Lakshmi Loves");
});

test("a busy backend is retried quietly and the person never sees an error", async ({ page }) => {
  await scenario({ busyOnce: true });
  await signIn(page);
  await expect(page.getByText("7 things need you.")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("We could not load Today")).toHaveCount(0);
  expect((await calls())["/api/v1/me/attention"]).toBe(2);
});

test("when a later refresh fails, Today keeps what it showed and says once that it may be old", async ({ page }) => {
  await page.clock.install();
  await signIn(page);
  await expect(page.getByText("7 things need you.")).toBeVisible();
  await expect(page.getByText("Confirmed so far")).toBeVisible();
  await scenario({ attention: "error", totals: "error" });
  await page.clock.fastForward(20_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByText("This may be out of date")).toHaveCount(1);
  await expect(page.getByText("7 things need you.")).toBeVisible();
  await expect(page.getByText("Confirmed so far")).toBeVisible();
  await expect(page.getByText("We could not load Today")).toHaveCount(0);
});

test("a payments failure does not take Today down with it", async ({ page }) => {
  await scenario({ totals: "error" });
  await signIn(page);
  await expect(page.getByText("7 things need you.")).toBeVisible();
  await expect(page.getByText("Payments could not be loaded")).toBeVisible();
});

test("the bell shows how many are unread, to a screen reader too", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("link", { name: "3 unread notifications" })).toBeVisible();
});

test("the navigation marks where you are, and a screen not built yet answers kindly", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("link", { name: "Home", exact: true }).first()).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", { name: "Record" }).first().click();
  await expect(page).toHaveURL(/\/app\/record$/);
  await expect(page.getByRole("heading", { name: "This screen is being built" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Record" }).first()).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", { name: "Back to Home" }).click();
  await expect(page).toHaveURL(/\/app$/);
});

test("on a laptop the navigation is a sidebar, on a phone a bar at the bottom", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await signIn(page);
  // Both bars are in the page; CSS shows one. (Role queries skip hidden elements, so these use the label.)
  const nav = page.locator('nav[aria-label="Main"]');
  await expect(nav).toHaveCount(2);
  const [top, bottom] = [nav.first(), nav.last()];
  await expect(top).toBeVisible();
  await expect(bottom).toBeHidden();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(top).toBeHidden();
  await expect(bottom).toBeVisible();
  const box = await bottom.boundingBox();
  expect(box!.y + box!.height).toBeGreaterThan(800); // pinned to the bottom of the phone screen
});

test("nothing scrolls sideways on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await signIn(page);
  await expect(page.getByText("7 things need you.")).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("when only the money figures fail to refresh, Today says it may be old, and one retry clears it", async ({ page }) => {
  await page.clock.install();
  await signIn(page);
  await expect(page.getByText("Confirmed so far")).toBeVisible();
  await scenario({ totals: "error" });
  await page.clock.fastForward(20_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByText("This may be out of date")).toHaveCount(1);
  await expect(page.getByText("Confirmed so far")).toBeVisible();
  await scenario({});
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("This may be out of date")).toHaveCount(0);
});
