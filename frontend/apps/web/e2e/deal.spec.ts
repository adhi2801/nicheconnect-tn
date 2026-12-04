import { expect, test, type Page } from "@playwright/test";

// One deal's page (D-212), for both sides, against the stand-in backend (e2e/mock-api.mjs).
const MOCK = "http://localhost:8098";
const scenario = (body: object) => fetch(`${MOCK}/__scenario`, { method: "POST", body: JSON.stringify(body) });

test.beforeEach(async () => { await fetch(`${MOCK}/__reset`, { method: "POST", body: "{}" }); });

async function signIn(page: Page, role: "Creator" | "Brand") {
  await page.goto("/sign-in");
  await page.locator("label", { hasText: new RegExp(`^${role}`) }).click();
  await page.getByLabel("Mobile number").fill("9876543210");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("6-digit code").fill("123456");
  await expect(page).toHaveURL(/\/app$/);
}

const panel = (page: Page, title: string) => page.getByRole("region", { name: title, exact: true });

test("a creator opens a deal from Today and sees the mission, the objective, the terms, the payment and the record", async ({ page }) => {
  await signIn(page, "Creator");
  await panel(page, "Coming up").locator("ul a").first().click();
  await expect(page).toHaveURL(/\/app\/deals\/m-2$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Spice box unboxing");
  await expect(page.getByText("With Madurai Masala Co.")).toBeVisible();
  await expect(page.getByText("Your move").first()).toBeVisible();
  // The mission (D-213): two checkpoints done, the draft next, three to come, said in words as well as drawn; the work is not sent yet,
  // so nothing past "Terms agreed" is ticked.
  const mission = panel(page, "Mission");
  await expect(mission).toContainText("2 of 6 checkpoints");
  await expect(mission.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "33");
  await expect(mission.locator('li[aria-current="step"]')).toContainText("Draft submitted");
  await expect(mission.locator("li").first()).toContainText("done");
  await expect(mission.locator("li").last()).toContainText("to come");
  await expect(panel(page, "Current objective")).toContainText("Send your work by");
  await expect(panel(page, "Current objective").getByRole("button", { name: "Send your work" })).toBeDisabled();
  // The terms: the deliverables as a list, the brand's note as text, and a warning beside a phone number in the other terms.
  const terms = panel(page, "The terms");
  await expect(terms).toContainText("2 × reel on Instagram");
  await expect(terms).toContainText("Show the sweets being packed, in Tamil.");
  await expect(terms).toContainText("Call me on 98765 43210 before posting.");
  await expect(terms.getByText("This text has contact details.")).toBeVisible();
  await expect(terms.getByRole("link")).toHaveCount(0); // nobody's words become a link
  await expect(panel(page, "Payment")).toContainText("No payment yet. It opens once the work is approved.");
  const record = panel(page, "The record");
  await expect(record).toContainText("The record holds together");
  await expect(record).toContainText("Terms unchanged since they were agreed");
  await expect(record).toContainText("4 sealed steps");
});

test("a creator whose payment was marked sees how and when, and can report or block the brand", async ({ page }) => {
  await signIn(page, "Creator");
  await page.goto("/app/deals/m-1");
  await expect(panel(page, "Current objective")).toContainText("Confirm you received the payment");
  await expect(panel(page, "Mission").locator('li[aria-current="step"]')).toContainText("Payment confirmed"); // marked paid is not confirmed
  const payment = panel(page, "Payment");
  await expect(payment).toContainText("₹7,000");
  await expect(payment).toContainText("Marked as paid");
  await expect(payment).toContainText("by UPI");
  await expect(payment).toContainText("Reference UTR 4521 0099 3871");
  await expect(payment).toContainText("Brands pay creators directly. Colyv records it.");
  await page.getByRole("button", { name: "Report or block" }).click();
  await expect(page.getByRole("dialog", { name: "Report or block Chennai Bakes" })).toBeVisible();
});

test("a brand sees its own move on a late payment, and the open dispute", async ({ page }) => {
  await signIn(page, "Brand");
  await page.goto("/app/deals/m-11");
  await expect(page.getByText("With Suresh Snaps")).toBeVisible();
  await expect(panel(page, "Current objective")).toContainText("Pay Suresh Snaps directly, then mark it as paid.");
  await expect(page.getByText("A dispute is open on this deal.")).toBeVisible();
  await expect(panel(page, "Payment")).toContainText("Late");
  await expect(panel(page, "Dispute")).toContainText("A dispute is open. Opened by the creator");
  await expect(page.getByRole("button", { name: "Report or block" })).toHaveCount(0); // a brand cannot yet report the creator from here (R14)
});

test("a finished deal has every checkpoint done; an ended one says how it ended, with no step current", async ({ page }) => {
  await signIn(page, "Creator");
  await page.goto("/app/deals/m-6");
  await expect(page.locator('li[aria-current="step"]')).toHaveCount(0);
  await expect(panel(page, "Mission")).toContainText("6 of 6 checkpoints");
  await expect(panel(page, "Mission").locator("li").last()).toContainText("done");
  await expect(panel(page, "Current objective")).toContainText("Mission complete. Both sides hold the same sealed record.");
  await page.goto("/app/deals/m-7");
  await expect(panel(page, "Current objective")).toContainText("This deal ended: the memo was declined.");
  await expect(panel(page, "Mission").locator('li[aria-current="step"]')).toHaveCount(0);
  await expect(page.getByText("Closed").first()).toBeVisible();
});

test("a finished deal whose record does not hold together is never shown as sealed or complete", async ({ page }) => {
  await scenario({ record: "broken" });
  await signIn(page, "Creator");
  await page.goto("/app/deals/m-6");
  await expect(panel(page, "Mission")).toContainText("5 of 6 checkpoints");
  await expect(panel(page, "Mission").locator('li[aria-current="step"]')).toContainText("Sealed & finished");
  await expect(panel(page, "Current objective")).toContainText("The record does not hold together.");
  await expect(panel(page, "Current objective")).not.toContainText("Mission complete");
});

test("a record that no longer holds together says so, and where", async ({ page }) => {
  await scenario({ record: "broken" });
  await signIn(page, "Brand");
  await page.goto("/app/deals/m-3");
  const record = panel(page, "The record");
  await expect(record).toContainText("The record does not hold together");
  await expect(record).toContainText("It stops matching at step 2.");
  await expect(record).toContainText("The terms differ from what was agreed");
});

test("a deal that does not exist, and a failed load, each say what happened", async ({ page }) => {
  await signIn(page, "Creator");
  await page.goto("/app/deals/m-nope");
  await expect(page.getByRole("heading", { name: "We could not find this deal" })).toBeVisible();
  await expect(page.getByRole("link", { name: "All deals" })).toHaveAttribute("href", "/app/deals");
  await scenario({ deal: "error" });
  await page.goto("/app/deals/m-2");
  await expect(page.getByText("This deal could not be loaded.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
});
