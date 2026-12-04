import { expect, test, type Page } from "@playwright/test";

// The landing's turning temple (frontend.md section 8b: no 3D work until the page is readable). The still the server
// sends is the first frame, so while the reader is at the top the canvas paints nothing: no decode, no draw on the
// main thread while the page loads (the landing's Total Blocking Time, 5 December 2026). Once the reader scrolls, the
// canvas takes over and turns the temple. With motion reduced, before the page opens or while it is open, no frame
// beyond the still is drawn, and none is fetched. At a phone's width and a laptop's (frontend.md section 3).

// Frames 1 to 47 are fetched only by the canvas (the still is frame 0), so their arrival is the canvas's own.
const ORBIT_ONLY = /\/landing\/orbit\/\d+\/f(0[1-9]|[1-4]\d)\.webp$/;
const OTHER_FRAMES = 47;
const VIEWS = [
  { name: "phone", width: 360, height: 780 },
  { name: "laptop", width: 1280, height: 800 },
] as const;

/** Waits until every frame only the canvas fetches has arrived, then two animation frames for any draw it queued. */
async function allFramesArrived(page: Page) {
  await expect
    .poll(
      () =>
        page.evaluate((pattern) => {
          const frames = performance.getEntriesByType("resource").map((entry) => new RegExp(pattern).exec(entry.name)?.[1]);
          return new Set(frames.filter(Boolean)).size;
        }, ORBIT_ONLY.source),
      { timeout: 20_000 },
    )
    .toBe(OTHER_FRAMES);
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
}

/** Lets the page's own idle work run: an idle callback queued now runs after any the page queued before it. */
async function idleWorkDone(page: Page) {
  await page.evaluate(() => new Promise<void>((done) => requestIdleCallback(() => setTimeout(done, 0))));
}

for (const view of VIEWS) {
  test.describe(view.name, () => {
    test.use({ viewport: { width: view.width, height: view.height }, colorScheme: "dark" });

    test("at the top the still stands alone; scrolling hands the turn to the canvas", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "no-preference" });
      await page.goto("/");
      const canvas = page.locator("canvas.landing-orbit");

      await allFramesArrived(page);
      await expect(canvas, "every frame has arrived and the reader is at the top: the canvas paints nothing").not.toHaveAttribute("data-ready");

      await page.mouse.wheel(0, 900);
      await expect(canvas).toHaveAttribute("data-ready", "true");
    });

    test("with motion reduced, no frame beyond the still is ever fetched or drawn", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
      const fetched: string[] = [];
      page.on("request", (request) => {
        if (ORBIT_ONLY.test(request.url())) fetched.push(request.url());
      });
      await page.goto("/");
      await idleWorkDone(page);
      await page.mouse.wheel(0, 900);
      await page.waitForLoadState("networkidle");
      expect(fetched).toEqual([]);
      await expect(page.locator("canvas.landing-orbit")).not.toHaveAttribute("data-ready");
    });

    test("motion reduced while the page is open stops the turn and shows the still; allowed again, it turns again", async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "no-preference" });
      await page.goto("/");
      const canvas = page.locator("canvas.landing-orbit");
      await allFramesArrived(page);
      await page.mouse.wheel(0, 900);
      await expect(canvas).toHaveAttribute("data-ready", "true");

      await page.emulateMedia({ reducedMotion: "reduce" });
      await expect(canvas, "the still shows at once").not.toHaveAttribute("data-ready");
      await page.mouse.wheel(0, 300);
      await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
      await expect(canvas, "scrolling draws nothing while motion is reduced").not.toHaveAttribute("data-ready");

      await page.emulateMedia({ reducedMotion: "no-preference" });
      await page.mouse.wheel(0, 300);
      await expect(canvas).toHaveAttribute("data-ready", "true");
    });
  });
}
