import { expect, test, type Page } from "@playwright/test";

// Brand: Deals (Figma "Colyv · Brands", HD-012, HD-032): what needs the brand first, then every other deal by campaign.
// The stand-in's to-dos match its deals: m-12 to pay (2 days late), m-11 in dispute and still to pay, m-9 an offer not sent,
// karthik.bites accepted with no offer written, m-3 finished work to check.
const MOCK = "http://localhost:8098";
const scenario = (body: object) => fetch(`${MOCK}/__scenario`, { method: "POST", body: JSON.stringify(body) });

test.beforeEach(async () => { await fetch(`${MOCK}/__reset`, { method: "POST", body: "{}" }); });

async function brandDeals(page: Page) {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: /^Brand/ }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page).toHaveURL(/\/app$/);
  await page.getByRole("link", { name: "Deals" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Deals" })).toBeVisible();
}

const todo = (page: Page) => page.getByRole("region", { name: /things? to do/i });
const rest = (page: Page) => page.getByRole("region", { name: "Everything else" });

test("the brand's to-dos come first, late first, each a sentence with one button to the deal", async ({ page }) => {
  await brandDeals(page);
  await expect(page.getByRole("link", { name: "Hire a creator" })).toHaveAttribute("href", "/app/creators");
  const card = page.getByRole("region", { name: "You have 6 things to do" });
  await expect(card).toContainText("Start with the top one");
  const rows = card.getByRole("listitem");
  await expect(rows).toHaveCount(6); // the campaign's applications live elsewhere
  await expect(rows.nth(0)).toContainText("Pay @suresh.snaps ₹6,500");
  await expect(rows.nth(0)).toContainText("2 days late");
  await expect(rows.nth(0)).toContainText("pay by UPI or bank transfer");
  await expect(rows.nth(0).getByRole("link", { name: "Open the payment" })).toHaveAttribute("href", "/app/deals/m-12");
  await expect(rows.nth(1)).toContainText("@suresh.snaps raised a dispute");
  await expect(rows.nth(1).getByRole("link", { name: "See the dispute" })).toHaveAttribute("href", "/app/deals/m-11/dispute");
  await expect(rows.nth(2)).toContainText("Finish and send your offer to @anand.cuts");
  await expect(rows.nth(2).getByRole("link", { name: "Finish the offer" })).toHaveAttribute("href", "/app/applications/a-m-9/memo");
  // accepted, and still waiting for an offer: the brand's move, so never "nothing needs you"
  await expect(rows.nth(3)).toContainText("Write your offer to @karthik.bites");
  await expect(rows.nth(3).getByRole("link", { name: "Write the offer" })).toHaveAttribute("href", "/app/applications/a-2/memo");
  await expect(rows.nth(4)).toContainText("@priya.eats sent the finished work for you to check"); // this deal agreed no draft, so none is mentioned
  await expect(rows.nth(4)).toContainText("Check by 30 Oct, then it approves itself");
  // a deal in dispute keeps its payment to-do, last as it is not late
  await expect(rows.nth(5)).toContainText("Pay @suresh.snaps ₹6,500");
  await expect(rows.nth(5)).toContainText("A dispute is open");
  await expect(rows.nth(0)).not.toContainText("A dispute is open");
  await expect(rows.nth(5).getByRole("link", { name: "Open the payment" })).toHaveAttribute("href", "/app/deals/m-11");
  await expect(rows.nth(4).getByRole("link", { name: "See the work" })).toHaveAttribute("href", "/app/deals/m-3");
});

test("everything else is grouped by campaign, each deal in plain words, ended deals counted at the foot", async ({ page }) => {
  await brandDeals(page);
  const card = rest(page);
  // one creator is late, so the card does not say all is well
  await expect(card.getByRole("link", { name: /@lakshmi\.loves/ }).nth(1)).toContainText("3 days late");
  await expect(card).toContainText("Your other deals, as they stand.");
  await expect(card.getByRole("heading", { level: 3 })).toHaveText(["Diwali sweets reel 1 creator", "Spice box unboxing 1 creator", "Millet snacks launch 1 creator", "Kolu set styling 1 creator"]);
  await expect(card.getByRole("link", { name: /@lakshmi\.loves/ }).first()).toContainText("Checking your payment arrived");
  await expect(card.getByRole("link", { name: /@karthik\.bites/ })).toContainText("Reading your offer");
  await expect(card.getByRole("link", { name: /@karthik\.bites/ })).toHaveAttribute("href", "/app/deals/m-4");
  await expect(card.getByRole("link", { name: /@divya\.daily/ })).toContainText("Agreed. The work comes next");
  // the to-dos' deals are not listed twice
  for (const handle of [/@priya\.eats/, /@suresh\.snaps/, /@anand\.cuts/]) await expect(card.getByRole("link", { name: handle })).toHaveCount(0);
  await expect(card.getByRole("link", { name: /Finished and closed deals/ })).toContainText("3");
});

test("a fee that differs from the counter-offer is said on the row", async ({ page }) => {
  await brandDeals(page);
  await expect(rest(page).getByRole("link", { name: /@karthik\.bites/ })).toContainText("Above the ₹4,500 you both agreed in the counter-offer");
  await expect(rest(page).getByRole("link", { name: /@divya\.daily/ })).toContainText("Below the ₹4,500 you both agreed in the counter-offer");
});

test("a fee taken out after a counter-offer is said on the row", async ({ page }) => {
  await scenario({ noFeeCounter: true, attention: "empty" });
  await brandDeals(page);
  const row = rest(page).getByRole("link", { name: /@priya\.eats/ });
  await expect(row).toContainText("No fee");
  await expect(row).toContainText("No fee in this memo. You both agreed ₹5,500 in the counter-offer.");
});

test("Show keeps one campaign's deals and its to-dos, and All campaigns brings them back", async ({ page }) => {
  await brandDeals(page);
  const show = page.getByLabel("Show");
  await expect(show.getByRole("option", { name: "Diwali sweets reel" })).toBeAttached();
  await show.selectOption({ label: "Diwali sweets reel" });
  await expect(page.getByRole("region", { name: "You have 1 thing to do" })).toContainText("Pay @suresh.snaps ₹6,500");
  await expect(rest(page).getByRole("heading", { level: 3 })).toHaveText(["Diwali sweets reel 1 creator"]);
  await show.selectOption({ label: "Filter coffee tasting" });
  await expect(page.getByRole("region", { name: "You have 2 things to do" })).toContainText("@priya.eats sent the finished work");
  await expect(rest(page)).toHaveCount(0); // its one deal is the to-do, and none has ended
  // Two calls fill the page, and choosing a campaign makes none (ux.md section 7).
  const { calls } = await (await fetch(`${MOCK}/__state`)).json();
  expect(calls["/api/v1/campaigns"] ?? 0).toBe(0);
  expect(calls["/api/v1/deal-memos/mine"]).toBe(1);
  await show.selectOption({ label: "All campaigns" });
  await expect(page.getByRole("region", { name: "You have 6 things to do" })).toBeVisible();
});

test("with no deals yet, the page says so calmly and offers the next step", async ({ page }) => {
  await scenario({ deals: "empty", attention: "empty" });
  await brandDeals(page);
  await expect(page.getByRole("heading", { name: "No deals yet" })).toBeVisible();
  await expect(page.getByText("When you write a creator an offer, the deal shows here.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Hire a creator" })).toHaveCount(2);
});

test("when every deal has ended, they are still counted and reachable", async ({ page }) => {
  await scenario({ allClosed: true, attention: "empty" });
  await brandDeals(page);
  await expect(page.getByText("None of your deals needs you right now. Anything else that does is on Home.")).toBeVisible();
  await expect(todo(page).getByRole("heading", { name: "Things to do" })).toBeVisible(); // Home may count others
  await expect(rest(page).getByRole("link", { name: /Finished and closed deals/ })).toHaveAttribute("href", "/app/record");
});

test("when the deals fail to load, it says so, and the retry works", async ({ page }) => {
  await scenario({ deals: "error" });
  await brandDeals(page);
  await expect(page.getByText("Your deals didn’t load")).toBeVisible();
  await scenario({ deals: "full" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(rest(page)).toBeVisible();
});

test("when only the to-dos fail, the other deals still show, and nothing claims there is nothing to do", async ({ page }) => {
  await scenario({ attention: "error" });
  await brandDeals(page);
  await expect(page.getByText("Your to-dos didn’t load, so a deal may need you without it showing here.")).toBeVisible();
  await expect(todo(page).getByRole("heading", { name: "Things to do" })).toBeVisible(); // not "0 things": we do not know
  await expect(rest(page)).toContainText("Your other deals, as they stand.");
  await expect(rest(page)).not.toContainText("Nothing for you to do");
  await expect(rest(page).getByRole("link", { name: /@priya\.eats/ })).toContainText("Waiting for your review");
});

test("when the API cuts the to-dos short, the page says some are not shown", async ({ page }) => {
  await scenario({ truncated: true });
  await brandDeals(page);
  await expect(todo(page)).toContainText("Some to-dos aren’t shown yet. Finish some of these to see the rest.");
  await expect(rest(page)).toContainText("Your other deals, as they stand.");
});

test("on a phone each to-do's button sits under its words, full width, and nothing scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await brandDeals(page);
  const button = page.getByRole("link", { name: "See the work" });
  await expect(button).toBeVisible();
  // Full width of its column: as wide as the to-do's words beside the initials (Figma 335:1581).
  const box = await button.boundingBox();
  // the column the words sit in (a sentence's own width depends on where its words wrap)
  const words = await page.getByText("@priya.eats sent the finished work", { exact: false }).locator("..").boundingBox();
  expect(Math.abs(box!.width - words!.width)).toBeLessThanOrEqual(1);
  expect(box!.y).toBeGreaterThan(words!.y + words!.height); // under the words, not beside them
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("on a short laptop screen the sidebar's account row can still be reached", async ({ page }) => {
  // 480 px: a 1366 x 768 laptop at 125% zoom with the browser's bars. The sidebar is taller than that.
  await page.setViewportSize({ width: 1366, height: 480 });
  await brandDeals(page);
  const aside = page.locator("aside").first();
  expect(await aside.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true);
  const account = page.getByRole("link", { name: /Your account/ }).first();
  await account.scrollIntoViewIfNeeded();
  await expect(account).toBeInViewport();
});

test("touch targets on a phone are at least 48 px", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await brandDeals(page);
  for (const target of [page.getByRole("link", { name: /notifications|unread/i }).first(), page.getByRole("link", { name: /Your account/ }).first(), page.getByLabel("Show"), page.getByRole("link", { name: "Help & support" })]) {
    const box = await target.boundingBox();
    expect(Math.min(box!.width, box!.height)).toBeGreaterThanOrEqual(48);
  }
});

test("on a laptop every to-do button keeps its words on one line, all the same width", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await brandDeals(page);
  const buttons = page.getByRole("region", { name: "You have 6 things to do" }).getByRole("link");
  await expect(buttons).toHaveCount(6); // all() does not wait: without this it can count none, before the to-dos arrive
  const boxes = await Promise.all((await buttons.all()).map((b) => b.boundingBox()));
  // A wrapped label still fits a 48 px button, so count the label's lines, not the button's height.
  for (const button of await buttons.all()) {
    const lines = await button.evaluate((el) => { const range = document.createRange(); range.selectNodeContents(el); return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size; });
    expect(lines, await button.textContent() ?? "").toBe(1);
  }
  expect(new Set(boxes.map((b) => Math.round(b!.width))).size).toBe(1);
});

test("when the to-dos are cut short and none of them is a deal's, the card does not claim there is nothing to do", async ({ page }) => {
  await scenario({ truncated: true });
  await brandDeals(page);
  await page.getByLabel("Show").selectOption({ label: "Kolu set styling" });
  await expect(todo(page).getByRole("heading", { name: "Things to do" })).toBeVisible();
  await expect(todo(page)).toContainText("Some to-dos aren’t shown yet. Finish the ones on Home to see the rest.");
  await expect(page.getByText(/needs you right now/)).toHaveCount(0);
});

test("when a later refresh fails, the deals stay on screen and the page says they may be old", async ({ page }) => {
  await page.clock.install();
  await brandDeals(page);
  await expect(rest(page)).toBeVisible();
  await scenario({ deals: "error" });
  await page.clock.fastForward(20_000); // past the 15 seconds a list counts as fresh
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange"))); // the tab is looked at again
  await expect(page.getByText("This may be out of date")).toBeVisible();
  await expect(rest(page)).toBeVisible();
  await expect(page.getByRole("region", { name: "You have 6 things to do" })).toBeVisible();
  await scenario({ deals: "full" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("This may be out of date")).toHaveCount(0);
});

test("a brand's payments are one tap from Deals: who, how much and where each stands", async ({ page }) => {
  await brandDeals(page);
  await page.getByRole("link", { name: "Payments" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Payments" })).toBeVisible();
  const table = page.getByRole("table", { name: "Payments" });
  await expect(table).toBeVisible();
  await expect(table.getByRole("link").first()).toHaveAttribute("href", /\/app\/deals\/m-/);
});

test("opened with no connection, the page says so instead of a skeleton for ever, and fills in once it is back", async ({ page }) => {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: /^Brand/ }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page.getByText(/things need you/)).toBeVisible();
  // The connection goes: the browser says so, and no call gets out.
  await page.route(`${MOCK}/api/**`, (route) => route.abort("internetdisconnected"));
  await page.evaluate(() => { Object.defineProperty(navigator, "onLine", { value: false, configurable: true }); window.dispatchEvent(new Event("offline")); });
  await page.getByRole("link", { name: "Deals" }).first().click();
  await expect(page.getByText("Your deals didn’t load")).toBeVisible();
  await expect(page.getByText("You look to be offline. Check your connection and try again.")).toBeVisible();
  await page.unroute(`${MOCK}/api/**`);
  await page.evaluate(() => { Object.defineProperty(navigator, "onLine", { value: true, configurable: true }); window.dispatchEvent(new Event("online")); });
  await expect(rest(page)).toBeVisible();
});

test("the kolam is kept for calm moments: none in the frame, one on the empty page", async ({ page }) => {
  await scenario({ deals: "empty", attention: "empty" });
  await brandDeals(page);
  await expect(page.getByText("Made in Tamil Nadu")).toBeVisible();
  await expect(page.locator("aside [data-root=kolam], aside img[src*=kolam]")).toHaveCount(0);
  const empty = page.locator("section").filter({ has: page.getByRole("heading", { name: "No deals yet" }) });
  await expect(empty.locator("[data-root=kolam]")).toBeVisible();
});

test("a campaign with nothing for the brand says so of that campaign only, and its on-time deal reads as moving along", async ({ page }) => {
  await brandDeals(page);
  await page.getByLabel("Show").selectOption({ label: "Kolu set styling" });
  await expect(todo(page)).toContainText("No deal on this campaign needs you right now. Choose All campaigns to see the rest.");
  await expect(todo(page).getByRole("heading", { name: "Things to do" })).toBeVisible();
  await expect(rest(page)).toContainText("Moving along. Nothing for you to do yet.");
});

test("work is checked against the draft only when the deal agreed one", async ({ page }) => {
  await scenario({ draftFirst: true });
  await brandDeals(page);
  await expect(todo(page)).toContainText("@priya.eats sent the finished work. Check it matches the draft");
});

test("a brand with more deals than the page holds is told the older ones are left out", async ({ page }) => {
  await scenario({ manyDeals: true });
  await brandDeals(page);
  await expect(rest(page)).toContainText(/Showing your newest \d+ deals\. Older ones aren’t listed or counted here\./);
});

test("to-dos that never loaded are asked for again without hiding the deals", async ({ page }) => {
  await page.clock.install();
  await scenario({ attention: "error" });
  await brandDeals(page);
  await expect(rest(page)).toBeVisible();
  await scenario({ attention: "hang" });
  await page.clock.fastForward(20_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect.poll(async () => (await (await fetch(`${MOCK}/__state`)).json()).calls["/api/v1/me/attention"]).toBeGreaterThan(1);
  await expect(rest(page)).toBeVisible();
});

test("a chosen campaign that has gone after a refresh gives way to all campaigns", async ({ page }) => {
  await page.clock.install();
  await brandDeals(page);
  await page.getByLabel("Show").selectOption({ label: "Kolu set styling" });
  await scenario({ allClosed: true, attention: "empty" });
  await page.clock.fastForward(20_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect(rest(page).getByRole("link", { name: /Finished and closed deals/ })).toContainText("3");
  await expect(page.getByLabel("Show")).toHaveValue("");
});

test("with no deals and to-dos that did not load, the page never says all is calm", async ({ page }) => {
  await scenario({ deals: "empty", attention: "error" });
  await brandDeals(page);
  await expect(page.getByText("Your to-dos didn’t load, so a deal may need you without it showing here.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "No deals yet" })).toHaveCount(0);
  await scenario({ deals: "empty" });
  await todo(page).getByRole("button", { name: "Try again" }).click();
  await expect(todo(page)).toContainText("Write your offer to @karthik.bites");
});

test("work the clock approved is never under \"nothing needs you\"", async ({ page }) => {
  await scenario({ clockApproved: true, attention: "empty" });
  await brandDeals(page);
  await expect(rest(page).getByRole("link", { name: /priya\.eats/ })).toContainText("Work approved. You pay next");
  await expect(todo(page)).toContainText("Your next move is on a deal below.");
  await expect(page.getByText(/needs you right now/)).toHaveCount(0);
});

test("an offer whose date has passed says it can no longer be accepted", async ({ page }) => {
  await scenario({ offerExpired: true });
  await brandDeals(page);
  await expect(rest(page).getByRole("link", { name: /karthik\.bites/ })).toContainText("The work’s due date has passed, so they can’t accept this offer");
  await expect(rest(page)).not.toContainText("Moving along");
});

test("when the deals fail but the to-dos load, late payments still show above the error", async ({ page }) => {
  await scenario({ deals: "error" });
  await brandDeals(page);
  await expect(page.getByText("Your deals didn’t load")).toBeVisible();
  await expect(todo(page).getByRole("listitem").first()).toContainText("2 days late");
  // And while it tries again: nothing vanishes behind a skeleton, and the keyboard keeps its place.
  await scenario({ slowDeals: 1500 });
  await page.getByRole("button", { name: "Try again" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Trying again…" })).toBeFocused();
  await expect(todo(page).getByRole("listitem").first()).toContainText("2 days late");
  await expect(rest(page)).toBeVisible();
  await expect(page.locator("#main")).toBeFocused();
});

test("a brand with no profile yet is sent to finish it, not told to try again", async ({ page }) => {
  await scenario({ profile: "missing", attention: "empty" });
  await brandDeals(page);
  await expect(page.getByText("Finish setting up your profile first.")).toBeVisible();
  await expect(page.locator("#main").getByRole("link", { name: "Set up my profile" })).toHaveAttribute("href", "/app/onboarding");
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
});

test("when only a to-do refresh fails, the page says it may be old; the retry says it is working and keeps the keyboard's place", async ({ page }) => {
  await page.clock.install();
  await brandDeals(page);
  await expect(page.getByRole("region", { name: "You have 6 things to do" })).toBeVisible();
  await scenario({ attention: "error" });
  await page.clock.fastForward(20_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  await expect(page.getByText("This may be out of date")).toHaveCount(1);
  // A second failure is new text, so a screen reader says it again; and only what failed is asked for.
  const calls = async () => (await (await fetch(`${MOCK}/__state`)).json()).calls as Record<string, number>;
  const before = await calls();
  await page.getByText("This may be out of date").evaluate((el) => el.setAttribute("data-first", ""));
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("[data-first]")).toHaveCount(0);
  await expect(page.getByText("This may be out of date")).toHaveCount(1);
  const after = await calls();
  expect(after["/api/v1/me/attention"]).toBeGreaterThan(before["/api/v1/me/attention"]);
  expect(after["/api/v1/deal-memos/mine"]).toBe(before["/api/v1/deal-memos/mine"]);
  await scenario({ slowAttention: 1500 });
  await page.getByRole("button", { name: "Try again" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Trying again…" })).toBeFocused();
  await page.clock.fastForward(2_000);
  await expect(page.getByText("This may be out of date")).toHaveCount(0);
  await expect(page.locator("#main")).toBeFocused();
});
