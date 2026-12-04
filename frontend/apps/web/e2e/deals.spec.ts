import { expect, test, type Page } from "@playwright/test";

// The Deals page (HD-011, Harish's choice of "Pipeline + list", D-213), against the stand-in backend (e2e/mock-api.mjs).
const MOCK = "http://localhost:8098";
const scenario = (body: object) => fetch(`${MOCK}/__scenario`, { method: "POST", body: JSON.stringify(body) });

test.beforeEach(async () => { await fetch(`${MOCK}/__reset`, { method: "POST", body: "{}" }); });

async function signInToDeals(page: Page, role: "Creator" | "Brand" = "Creator") {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: new RegExp(`^${role}`) }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page).toHaveURL(/\/app$/);
  await page.getByRole("link", { name: "Deals" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Deals" })).toBeVisible();
}

const pipeline = (page: Page) => page.getByRole("group", { name: "Deals by stage" });
const segment = (page: Page, stage: string) => pipeline(page).getByRole("button", { name: new RegExp(`^${stage}`) });
const list = (page: Page) => page.getByRole("region", { name: "Deals", exact: true });
const group = (page: Page, name: string) => page.getByRole("group", { name: new RegExp(`^${name}`) });
const rows = (page: Page) => list(page).getByRole("listitem");
// A row's button is its deal's name and campaign; the row (its list item) holds the rest.
const opener = (page: Page, campaign: string) => list(page).getByRole("button", { name: new RegExp(campaign) });
const row = (page: Page, campaign: string) => rows(page).filter({ has: page.getByRole("button", { name: new RegExp(campaign) }) });
const figure = (page: Page, label: string) => page.locator("dt", { hasText: label }).locator("xpath=following-sibling::dd");

test("a creator sees the summary, the pipeline in five stages, and one list in order of what needs them", async ({ page }) => {
  await signInToDeals(page);
  await expect(figure(page, "Need you")).toHaveText("4");
  await expect(figure(page, "Waiting on others")).toHaveText("2");
  await expect(figure(page, "Open deal value")).toHaveText("₹34,700"); // every live deal not yet finished
  for (const [stage, count] of [["Memo sent", 1], ["Agreed", 1], ["In progress", 2], ["Payment", 2], ["Done", 1]] as const) {
    await expect(segment(page, stage)).toContainText(String(count));
  }
  await expect(segment(page, "Draft")).toHaveCount(0); // a creator never sees a brand's unsent memo
  await expect(segment(page, "In progress")).toHaveAccessibleName(/1 yours/); // said to a screen reader on every screen size
  await expect(group(page, "Needs you").getByRole("listitem")).toHaveCount(4);
  await expect(group(page, "Waiting on others").getByRole("listitem")).toHaveCount(2);
  await expect(group(page, "Finished").getByRole("listitem")).toHaveCount(1);
  // Within a group the nearest date comes first; a deal with no date goes last.
  await expect(group(page, "Needs you").getByRole("listitem").first()).toContainText("Spice box unboxing");
  await expect(group(page, "Needs you").getByRole("listitem").nth(1)).toContainText("Kolu set styling");
  // The section is named by its heading, the stages by their group, each once.
  await expect(page.getByRole("region", { name: "Pipeline" })).toBeVisible();
  await expect(page.getByRole("group", { name: "Deals by stage" })).toHaveCount(1);
});

test("each row says who, which campaign, what to do or who it waits on, when, and the fee", async ({ page }) => {
  await signInToDeals(page);
  const spice = row(page, "Spice box unboxing");
  await expect(spice).toContainText("Madurai Masala Co.");
  await expect(spice).toContainText("Send your work");
  await expect(spice).toContainText("In 2 days");
  await expect(spice).toContainText("₹6,500");
  // The button is named by what it shows (the deal's name and campaign); the rest of the row is its description, so a screen reader
  // hears the button, then the progress, the move, the date and the fee.
  await expect(opener(page, "Spice box unboxing")).toHaveAccessibleName("Madurai Masala Co. Spice box unboxing");
  await expect(opener(page, "Spice box unboxing")).toHaveAccessibleDescription(/2 of 5 steps.*Send your work.*In 2 days.*₹6,500/);
  await expect(row(page, "Filter coffee tasting")).toContainText("Brand reviewing your work");
  // The brand's late payment: the date is the payment's, said in red words, and the open dispute is on the row.
  const combo = row(page, "Combo meal reels");
  await expect(combo).toContainText("Waiting for the brand to pay");
  await expect(combo).toContainText("3 days late");
  await expect(combo).toContainText("Dispute open");
  // A payment already marked paid is late for nobody: the creator's move is to confirm it, with no date against it.
  await expect(row(page, "Diwali sweets reel")).toContainText("Confirm payment");
  await expect(row(page, "Diwali sweets reel")).not.toContainText("late");
});

test("a pipeline stage filters the list, pressed again or 'Show every stage' brings it all back", async ({ page }) => {
  await signInToDeals(page);
  await expect(rows(page)).toHaveCount(7);
  await segment(page, "In progress").click();
  await expect(segment(page, "In progress")).toHaveAttribute("aria-pressed", "true");
  await expect(rows(page)).toHaveCount(2);
  await expect(row(page, "Spice box unboxing")).toBeVisible();
  await expect(row(page, "Filter coffee tasting")).toBeVisible();
  await segment(page, "Done").click();
  await expect(rows(page)).toHaveCount(1);
  await expect(group(page, "Finished")).toBeVisible();
  await page.getByRole("button", { name: "Show every stage" }).click();
  await expect(rows(page)).toHaveCount(7);
  await segment(page, "Payment").click();
  await segment(page, "Payment").click();
  await expect(rows(page)).toHaveCount(7);
  await expect(segment(page, "Payment")).toHaveAttribute("aria-pressed", "false");
  // While one stage is shown the others' bars fade, but never their words: they stay readable and pressable.
  await segment(page, "Agreed").click();
  const label = segment(page, "Memo sent").getByText("Memo sent");
  expect(await label.evaluate((e) => { let o = 1; for (let n: Element | null = e; n; n = n.parentElement) o *= Number(getComputedStyle(n).opacity); return o; })).toBe(1);
});

test("a row opens the deal's mission in a drawer: where it is, the objective, and the way to the full deal", async ({ page }) => {
  await signInToDeals(page);
  await row(page, "Spice box unboxing").click();
  const drawer = page.getByRole("dialog", { name: "Spice box unboxing" });
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText("With Madurai Masala Co. · ₹6,500");
  const mission = drawer.getByRole("region", { name: "Mission" });
  await expect(mission).toContainText("2 of 6 checkpoints");
  await expect(mission.locator('li[aria-current="step"]')).toContainText("Draft submitted");
  const objective = drawer.getByRole("region", { name: "Current objective" });
  await expect(objective).toContainText("Send your work by");
  await expect(objective.getByRole("button", { name: "Send your work" })).toBeDisabled(); // wired in the next step, and labelled so
  await expect(objective).toContainText("Coming next");
  await expect(drawer.getByRole("link", { name: "Open the full deal" })).toHaveAttribute("href", "/app/deals/m-2");
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
});

test("the drawer works from the keyboard and gives focus back to the row it came from", async ({ page }) => {
  await signInToDeals(page);
  await opener(page, "Kolu set styling").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Kolu set styling" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(opener(page, "Kolu set styling")).toBeFocused();
});

test("a deal waiting on the other side says so in the drawer, with no button to press", async ({ page }) => {
  await signInToDeals(page);
  await row(page, "Filter coffee tasting").click();
  // This deal's work reads as approved while the API still has it in progress: the stage wins, so the mission stops at approval.
  const mission = page.getByRole("dialog").getByRole("region", { name: "Mission" });
  await expect(mission).toContainText("3 of 6 checkpoints");
  await expect(mission.locator('li[aria-current="step"]')).toContainText("Approved & live");
  const objective = page.getByRole("dialog").getByRole("region", { name: "Current objective" });
  await expect(objective).toContainText("Waiting on Tanjore Coffee");
  await expect(objective.getByRole("button")).toHaveCount(0);
});

test("deals that ended without being done are folded away at the end, and open on request", async ({ page }) => {
  await signInToDeals(page);
  const fold = page.locator("details", { hasText: "Closed deals" });
  await expect(fold).toContainText("2 declined or cancelled");
  await expect(rows(page)).toHaveCount(7);
  await fold.locator("summary").click();
  await expect(rows(page)).toHaveCount(9);
  await expect(fold.getByRole("listitem").first()).toContainText("Ended");
});

test("a brand sees its campaigns, its unsent memo as a move to make, and one campaign at a time", async ({ page }) => {
  await signInToDeals(page, "Brand");
  await expect(figure(page, "Need you")).toHaveText("3");
  await expect(figure(page, "Waiting on others")).toHaveText("4");
  // The unsent draft is the brand's move, so it has its own stage, and the "yours" badges add up to "Need you".
  await expect(segment(page, "Draft")).toHaveAccessibleName(/1 yours/);
  const draft = row(page, "Protein laddu launch");
  await expect(draft).toContainText("Anand Cuts");
  await expect(draft).toContainText("Send the memo"); // the brand's own move, not "Not sent yet"
  await expect(draft).toContainText("Barter");
  await expect(row(page, "Combo meal reels")).toContainText("Mark as paid");
  const campaigns = page.getByRole("group", { name: "Campaigns" });
  await expect(campaigns.getByRole("button", { name: /All campaigns/ })).toHaveAttribute("aria-pressed", "true");
  await campaigns.getByRole("button", { name: /Combo meal reels/ }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Combo meal reels" })).toBeVisible();
  await expect(rows(page)).toHaveCount(1);
  await expect(figure(page, "Need you")).toHaveText("1");
  await expect(page.locator("details", { hasText: "Closed deals" })).toHaveCount(0); // the closed deals belong to other campaigns
  await campaigns.getByRole("button", { name: /All campaigns/ }).click();
  await expect(rows(page)).toHaveCount(8);
});

test("payments sit in their own tab with who, how much and where each stands, in words", async ({ page }) => {
  await signInToDeals(page);
  await page.getByRole("button", { name: "Payments" }).click();
  await expect(page.getByRole("button", { name: "Payments" })).toHaveAttribute("aria-pressed", "true");
  await expect(list(page)).toHaveCount(0);
  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader", { name: "Brand" })).toBeVisible();
  await expect(table).toContainText("Chennai Bakes");
  await expect(table).toContainText("₹7,000");
  await expect(table).toContainText("Marked paid");
  await expect(table).toContainText("3 days late");
  await expect(table).toContainText("Confirmed received");
  await page.getByRole("button", { name: "Deals", exact: true }).click();
  await expect(rows(page)).toHaveCount(7);
});

test("a brand's payments name the creator", async ({ page }) => {
  await signInToDeals(page, "Brand");
  await page.getByRole("button", { name: "Payments" }).click();
  const table = page.getByRole("table");
  await expect(table.getByRole("columnheader", { name: "Creator" })).toBeVisible();
  await expect(table).toContainText("Suresh Snaps");
});

test("a row with no names from the API says so plainly instead of leaving a gap", async ({ page }) => {
  await scenario({ names: false });
  await signInToDeals(page);
  await expect(rows(page).first()).toContainText("Awaiting details");
  await expect(rows(page).first()).toContainText("Deal memo");
});

test("with no deals the page says how one starts, and points forward", async ({ page }) => {
  await scenario({ deals: "empty" });
  await signInToDeals(page);
  await expect(page.getByRole("heading", { name: "No deals yet" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Browse campaigns" }).first()).toHaveAttribute("href", "/app/discover");
  await expect(pipeline(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Payments" })).toHaveCount(0);
});

test("a failed load says what happened and the retry brings the list back", async ({ page }) => {
  await scenario({ deals: "error" });
  await signInToDeals(page);
  await expect(page.getByRole("alert").filter({ hasText: "We could not load your deals" })).toBeVisible();
  await scenario({ deals: "full" });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(rows(page)).toHaveCount(7);
});

test("on a phone nothing scrolls sideways, every stage name shows, the move is never cut off, and a late date still shows", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 }); // the narrowest phone frontend.md supports
  await signInToDeals(page);
  await expect(rows(page)).toHaveCount(7);
  const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(pageOverflow).toBeLessThanOrEqual(0);
  for (const stage of ["Memo sent", "Agreed", "In progress", "Payment", "Done"]) await expect(segment(page, stage)).toBeVisible();
  // Every stage's count sits on the same line, whether its name took one line or two.
  const tops = await pipeline(page).locator(".type-figure").evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
  expect(new Set(tops).size).toBe(1);
  const cut = await list(page).getByText("Send your work", { exact: false }).first().evaluate((e) => e.scrollWidth > e.clientWidth);
  expect(cut).toBe(false);
  // The date sits under the fee on a phone (the Due column is a laptop's), and is still the row's description for a screen reader.
  await expect(row(page, "Combo meal reels").getByText("3 days late").filter({ visible: true })).toBeVisible();
  await expect(row(page, "Spice box unboxing").getByText("In 2 days").filter({ visible: true })).toBeVisible();
  await expect(opener(page, "Spice box unboxing")).toHaveAccessibleDescription(/In 2 days/);
});

test("on a laptop every row's columns line up with the headings", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await signInToDeals(page);
  // The status of every row starts at the same x as the "Status" heading, and every fee ends where "Fee" ends.
  const edges = (col: string, side: "left" | "right") => list(page).locator(`[data-col="${col}"]`).evaluateAll((els, sd) => els.map((e) => Math.round(e.getBoundingClientRect()[sd as "left"])), side);
  await page.locator("details summary", { hasText: "Closed deals" }).click(); // the closed rows line up too
  await expect(rows(page)).toHaveCount(9);
  const lefts = await edges("status", "left");
  expect(lefts.length).toBe(10); // the heading and nine rows
  expect(new Set(lefts).size).toBe(1);
  const rights = await edges("fee", "right");
  expect(rights.length).toBe(10);
  expect(new Set(rights).size).toBe(1);
});
