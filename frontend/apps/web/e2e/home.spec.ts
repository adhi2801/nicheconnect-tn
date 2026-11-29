import { expect, test } from "@playwright/test";

// Home links only to pages that exist (review finding M10): every link a visitor can follow answers, none ends in "not found".
test("every link on Home, at a phone's width and a laptop's, opens a page that exists", async ({ page }) => {
  for (const width of [360, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/");
    const hrefs = await page.locator('a[href^="/"]').evaluateAll((links) => [...new Set(links.map((a) => a.getAttribute("href") ?? ""))]);
    expect(hrefs.length, "Home has links to check").toBeGreaterThan(0);
    for (const href of hrefs.filter((h) => !h.startsWith("/#"))) {
      const answer = await page.request.get(href);
      expect(answer.status(), `${href} answers`).toBeLessThan(400);
    }
  }
});

test("Home shows visitors no empty design boxes until a design fills them", async ({ page }) => {
  await page.goto("/");
  for (const id of ["home.hero", "home.product", "home.record"]) await expect(page.locator(`[data-slot="${id}"]`)).toBeHidden();
  await expect(page.locator(".design-slot-frame").first()).toBeHidden();
});
