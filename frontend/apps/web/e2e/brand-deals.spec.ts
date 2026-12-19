import { expect, test, type Page } from "@playwright/test";

// Brand: Deals (Figma "Colyv · Brands", HD-012, HD-032): what needs the brand first, then every other deal by campaign.
// The stand-in's to-dos match its deals: m-12 to pay (2 days late), m-11 in dispute and still to pay, m-9 an offer not sent,
// m-3 a post to check.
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
  const card = page.getByRole("region", { name: "You have 5 things to do" });
  await expect(card).toContainText("Start with the top one");
  const rows = card.getByRole("listitem");
  await expect(rows).toHaveCount(5); // the campaign's applications and the memo not yet written live elsewhere
  await expect(rows.nth(0)).toContainText("Pay @suresh.snaps ₹6,500");
  await expect(rows.nth(0)).toContainText("2 days late");
  await expect(rows.nth(0)).toContainText("pay by UPI or bank transfer");
  await expect(rows.nth(0).getByRole("link", { name: "Open the payment" })).toHaveAttribute("href", "/app/deals/m-12");
  await expect(rows.nth(1)).toContainText("@suresh.snaps raised a dispute");
  await expect(rows.nth(1).getByRole("link", { name: "See the dispute" })).toHaveAttribute("href", "/app/deals/m-11/dispute");
  await expect(rows.nth(2)).toContainText("Finish and send your offer to @anand.cuts");
  await expect(rows.nth(2).getByRole("link", { name: "Finish the offer" })).toHaveAttribute("href", "/app/applications/a-m-9/memo");
  await expect(rows.nth(3)).toContainText("@priya.eats posted it and sent the link. Check it matches the draft you approved");
  await expect(rows.nth(3)).toContainText("Check by 30 Oct, then it approves itself");
  // a deal in dispute keeps its payment to-do, last as it is not late
  await expect(rows.nth(4)).toContainText("Pay @suresh.snaps ₹6,500");
  await expect(rows.nth(4).getByRole("link", { name: "Open the payment" })).toHaveAttribute("href", "/app/deals/m-11");
  await expect(rows.nth(3).getByRole("link", { name: "See the post" })).toHaveAttribute("href", "/app/deals/m-3");
});

test("everything else is grouped by campaign, each deal in plain words, ended deals counted at the foot", async ({ page }) => {
  await brandDeals(page);
  const card = rest(page);
  await expect(card).toContainText("Moving along. Nothing for you to do yet.");
  await expect(card.getByRole("heading", { level: 3 })).toHaveText(["Diwali sweets reel · 1 creator", "Spice box unboxing · 1 creator", "Millet snacks launch · 1 creator", "Kolu set styling · 1 creator"]);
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
  await expect(rest(page).getByRole("heading", { level: 3 })).toHaveText(["Diwali sweets reel · 1 creator"]);
  await show.selectOption({ label: "Filter coffee tasting" });
  await expect(page.getByRole("region", { name: "You have 1 thing to do" })).toContainText("@priya.eats posted it");
  await expect(rest(page)).toHaveCount(0); // its one deal is the to-do, and none has ended
  await show.selectOption({ label: "All campaigns" });
  await expect(page.getByRole("region", { name: "You have 5 things to do" })).toBeVisible();
});

test("a campaign with no deals says so, and points back to all campaigns", async ({ page }) => {
  await brandDeals(page);
  await page.getByLabel("Show").selectOption({ label: "Pongal hampers" });
  await expect(page.getByRole("heading", { name: "No deals on this campaign yet" })).toBeVisible();
  await expect(page.getByText("Choose All campaigns to see the rest.")).toBeVisible();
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
  await expect(page.getByText("Nothing needs you right now. When something does, it shows here first.")).toBeVisible();
  await expect(rest(page).getByRole("link", { name: /Finished and closed deals/ })).toHaveAttribute("href", "/app/record");
});

test("when the deals fail to load, it says so, campaigns are not asked for, and the retry works", async ({ page }) => {
  await scenario({ deals: "error" });
  await brandDeals(page);
  await expect(page.getByText("Your deals didn’t load")).toBeVisible();
  const state = await (await fetch(`${MOCK}/__state`)).json();
  expect(state.calls["/api/v1/campaigns"] ?? 0).toBe(0); // asked for only once the page has its deals
  await scenario({ deals: "full" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(rest(page)).toBeVisible();
});

test("when only the to-dos fail, the other deals still show, and nothing claims there is nothing to do", async ({ page }) => {
  await scenario({ attention: "error" });
  await brandDeals(page);
  await expect(page.getByText("Your to-dos didn’t load. Your other deals are below.")).toBeVisible();
  await expect(todo(page).getByRole("heading", { name: "Things to do" })).toBeVisible(); // not "0 things": we do not know
  await expect(rest(page)).toContainText("Your other deals, as they stand.");
  await expect(rest(page)).not.toContainText("Nothing for you to do");
  await expect(rest(page).getByRole("link", { name: /@priya\.eats/ })).toContainText("Waiting for your review");
});

test("when the API cuts the to-dos short, the page says some are not shown", async ({ page }) => {
  await scenario({ truncated: true });
  await brandDeals(page);
  await expect(todo(page)).toContainText("Some to-dos aren’t shown here. Home has them all.");
  await expect(rest(page)).toContainText("Your other deals, as they stand.");
});

test("when the campaign list fails, Show says so instead of looking empty", async ({ page }) => {
  await scenario({ campaigns: "error" });
  await brandDeals(page);
  await expect(page.getByRole("status").filter({ hasText: "Campaigns didn’t load" })).toBeVisible();
});

test("on a phone each to-do's button sits under its words, full width, and nothing scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await brandDeals(page);
  const button = page.getByRole("link", { name: "See the post" });
  await expect(button).toBeVisible();
  // Full width of its column: as wide as the to-do's words beside the initials (Figma 335:1581).
  const box = await button.boundingBox();
  // the column the words sit in (a sentence's own width depends on where its words wrap)
  const words = await page.getByText("@priya.eats posted it and sent the link", { exact: false }).locator("..").boundingBox();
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
  const buttons = page.getByRole("region", { name: "You have 5 things to do" }).getByRole("link");
  const boxes = await Promise.all((await buttons.all()).map((b) => b.boundingBox()));
  // A wrapped label still fits a 48 px button, so count the label's lines, not the button's height.
  for (const button of await buttons.all()) {
    const lines = await button.evaluate((el) => { const range = document.createRange(); range.selectNodeContents(el); return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size; });
    expect(lines, await button.textContent() ?? "").toBe(1);
  }
  expect(new Set(boxes.map((b) => Math.round(b!.width))).size).toBe(1);
});

test("while another campaign loads, the page is marked busy and the to-dos stay with the deals on screen", async ({ page }) => {
  await scenario({ slowFiltered: 2500 });
  await brandDeals(page);
  await page.getByLabel("Show").selectOption({ label: "Pongal hampers" });
  // still All campaigns' deals on screen, so still all their to-dos, and never "nothing to do"
  const content = page.locator("[aria-busy=true]").filter({ has: rest(page) });
  await expect(content).toBeVisible();
  await expect(page.getByRole("region", { name: "You have 5 things to do" })).toBeVisible();
  await expect(page.getByText("Nothing needs you right now")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "No deals on this campaign yet" })).toBeVisible({ timeout: 6000 });
});

test("when the to-dos are cut short and none of them is a deal's, the card does not claim there is nothing to do", async ({ page }) => {
  await scenario({ truncated: true });
  await brandDeals(page);
  await page.getByLabel("Show").selectOption({ label: "Kolu set styling" });
  await expect(todo(page).getByRole("heading", { name: "Things to do" })).toBeVisible();
  await expect(todo(page)).toContainText("Some to-dos aren’t shown here. Home has them all.");
  await expect(page.getByText("Nothing needs you right now")).toHaveCount(0);
});
