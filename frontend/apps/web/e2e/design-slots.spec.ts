import { expect, test, type Browser, type Page } from "@playwright/test";

// HD-002 (frontend/design/DESIGN_DECISIONS.md), as a test: a design added to a slot later must not affect the website "in any way".
// Every slot on the page is filled with a deliberately unruly design (a layer fixed over the whole window, a box thousands of pixels
// wide placed far outside the slot, oversized text, a sticky shadow, and a popover and a modal dialog opened by script, which use the
// browser's top layer) and the rest of the page is compared before and after: the place and size of every element outside the slots,
// and every pixel outside them.

// Pages with design slots, and who is signed in to see them. A page added to the website with a slot is added here.
const PAGES: { path: string; role?: "Brand" | "Creator" }[] = [{ path: "/" }, { path: "/app", role: "Brand" }];
const MOCK = "http://localhost:8098";

// Optional slots (and the cards around them) are not drawn until a design fills them. To prove what a design will do once it is
// there, they are drawn for the test, before and after, exactly as a filled slot would be.
const SHOW_OPTIONAL = ".design-slot[data-optional] { display: block !important; } .design-slot-frame { display: block !important; }";
const VIEWS = [
  { name: "phone", width: 360, height: 780 },
  { name: "laptop", width: 1280, height: 800 },
] as const;

const UNRULY = `
  <div data-unruly style="position:fixed;inset:0;z-index:2147483647;background:#ff00ff"></div>
  <div data-unruly style="position:absolute;left:-2000px;top:-2000px;width:6000px;height:6000px;background:rgb(0 200 0 / 0.6)"></div>
  <div data-unruly style="width:3000px;height:3000px;margin:-120px;font:900 240px/1 serif;color:#0000ff">AN UNRULY DESIGN</div>
  <div data-unruly style="position:sticky;top:0;height:9000px;box-shadow:0 0 0 4000px #ff0000"></div>`;

// Where every element outside the slots sits (the slots' own boxes included), rounded to a hundredth of a pixel.
const layout = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll("body *")]
      .filter((el) => el.matches("[data-slot]") || !el.closest("[data-slot]"))
      .map((el) => {
        const r = el.getBoundingClientRect();
        return `${el.tagName} ${[r.x, r.y + window.scrollY, r.width, r.height].map((n) => Math.round(n * 100) / 100).join(",")}`;
      }),
  );

// Pixels are compared in a browser canvas (no image library). Chrome's anti-aliasing of an edge can change by a few levels between two
// screenshots of the same page with nothing changed at all (measured 27 November 2026: one pixel at a button's rounded edge, 9 of 255,
// flipping on every screenshot). So a pixel may move by at most EDGE levels, and only on a handful of pixels; anything a design could
// draw outside its box (the unruly one paints whole areas in pure magenta, green, red and blue) changes pixels by up to 255.
// A change of at most UNSEEN levels is below what an eye can tell apart, so it is not counted at all. Seen on CI (Linux Chrome, run
// 47481815434, 5 December 2026): opening the test's popover and dialog re-composites the page, and the translucent logo pill blended
// over the page's gradient came out 1 or 2 levels different on 82 pixels; nothing was painted outside a slot. macOS shows none.
const EDGE = 12;
const UNSEEN = 2;
const MAX_EDGE_PIXELS = 50;
async function pixelChange(browser: Browser, before: Buffer, after: Buffer) {
  const page = await browser.newPage();
  try {
    return await page.evaluate(async ([a, b, unseen]) => {
      const load = (src: string) => new Promise<HTMLImageElement>((done) => { const img = new Image(); img.onload = () => done(img); img.src = `data:image/png;base64,${src}`; });
      const pixels = (img: HTMLImageElement) => {
        const canvas = document.createElement("canvas");
        canvas.width = img.width;
        canvas.height = img.height;
        const context = canvas.getContext("2d")!; // a 2D context always exists on a fresh canvas
        context.drawImage(img, 0, 0);
        return context.getImageData(0, 0, img.width, img.height).data;
      };
      const [x, y] = await Promise.all([load(a), load(b)]);
      if (x.width !== y.width || x.height !== y.height) return { sameSize: false, largest: 255, changed: Infinity, where: [] as number[][] };
      const p = pixels(x), q = pixels(y);
      let largest = 0, changed = 0;
      const where: number[][] = []; // a sample of where pixels changed (x, y in page pixels), so a failure says where to look
      for (let i = 0; i < p.length; i += 4) {
        const d = Math.max(Math.abs(p[i]! - q[i]!), Math.abs(p[i + 1]! - q[i + 1]!), Math.abs(p[i + 2]! - q[i + 2]!)); // in bounds: i < length
        if (d > Number(unseen)) {
          changed += 1;
          if (where.length < 12 && changed % 7 === 1) where.push([(i / 4) % x.width, Math.floor(i / 4 / x.width), d]);
        }
        largest = Math.max(largest, d);
      }
      return { sameSize: true, largest, changed, where };
    }, [before.toString("base64"), after.toString("base64"), String(UNSEEN)]);
  } finally {
    await page.close();
  }
}

for (const { path, role } of PAGES) {
  for (const view of VIEWS) {
    test(`${path}: a design in any slot changes nothing outside it, ${view.name}`, async ({ page, browser }) => {
      await fetch(`${MOCK}/__reset`, { method: "POST", body: "{}" });
      await page.setViewportSize({ width: view.width, height: view.height });
      // Cards that slide in would be measured mid-slide: the page is judged at rest, with motion off and every animation finished.
      await page.emulateMedia({ reducedMotion: "reduce" });
      if (role) {
        await page.goto("/sign-in");
        await page.locator("label", { hasText: new RegExp(`^${role}`) }).click();
        await page.getByLabel("Mobile number").fill("9876543210");
        await page.getByRole("button", { name: "Send code" }).click();
        await page.getByLabel("6-digit code").fill("123456");
        await expect(page).toHaveURL(/\/app$/);
      }
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
      await expect(page.locator('[aria-busy="true"]')).toHaveCount(0); // every card has its data: nothing will move by itself between the two looks
      await page.addStyleTag({ content: SHOW_OPTIONAL });
      await page.evaluate(() => document.fonts.ready);
      await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getComputedTiming().iterations === Infinity));
      const slots = page.locator("[data-slot]");
      expect(await slots.count(), "the page has design slots to fill").toBeGreaterThan(0);
      // Every slot has a real box: one that collapsed to nothing would pass this test while hiding its design.
      for (const box of await slots.evaluateAll((els) => els.filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect().height))) expect(box).toBeGreaterThan(0);

      // The slots are covered with grey boxes a hair larger than they are, then the page is photographed. (Playwright's own mask covers whole
      // pixels, and a slot at a fractional position has an edge row that is half its own: seen on 28 November 2026, so the margin.)
      const shot = async () => {
        await page.evaluate((margin) => {
          const width = document.documentElement.scrollWidth, scrolled = window.scrollY;
          for (const slot of document.querySelectorAll("[data-slot]")) {
            const r = slot.getBoundingClientRect();
            if (r.width === 0) continue;
            const left = Math.max(0, r.left - margin), right = Math.min(width, r.right + margin);
            const cover = document.createElement("div");
            cover.setAttribute("data-cover", "");
            cover.style.cssText = `position:absolute;z-index:2147483647;background:#808080;left:${left}px;top:${r.top + scrolled - margin}px;width:${right - left}px;height:${r.height + margin * 2}px`;
            document.body.appendChild(cover);
          }
        }, 2);
        const image = await page.screenshot({ fullPage: true, animations: "disabled", caret: "hide" });
        await page.evaluate(() => document.querySelectorAll("[data-cover]").forEach((el) => el.remove()));
        return image;
      };
      const before = { layout: await layout(page), image: await shot() };

      await page.evaluate((html) => {
        for (const slot of document.querySelectorAll("[data-slot]")) {
          slot.insertAdjacentHTML("afterbegin", html);
          // The top layer, which no containment holds: a popover and a modal dialog as large as the window, opened by script.
          const pop = document.createElement("div");
          pop.setAttribute("popover", "manual");
          pop.setAttribute("data-unruly", "");
          pop.style.cssText = "inset:0;width:100vw;height:100vh;background:#ff00ff";
          slot.prepend(pop);
          try { pop.showPopover(); } catch { /* a browser without popovers cannot escape this way either */ }
          const dialog = document.createElement("dialog");
          dialog.setAttribute("data-unruly", "");
          dialog.style.cssText = "width:100vw;height:100vh;max-width:none;max-height:none;background:#00ff00";
          slot.prepend(dialog);
          try { dialog.showModal(); } catch { /* as above */ }
        }
      }, UNRULY);
      expect(await page.locator("[data-unruly]").count(), "the unruly design is in every slot").toBe((await slots.count()) * 6);

      expect(await layout(page), "no element outside the slots moved or changed size").toEqual(before.layout);
      const change = await pixelChange(browser, before.image, await shot());
      expect(change.sameSize, "the page is the same size").toBe(true);
      expect(change.largest, "no pixel outside the slots changed beyond edge smoothing").toBeLessThanOrEqual(EDGE);
      // Where the changed pixels are, and what sits there, said in the failure (CI keeps no screenshots).
      const scale = await page.evaluate(() => window.devicePixelRatio);
      const at = change.changed > MAX_EDGE_PIXELS ? await page.evaluate(({ points, ratio }) => points.map(([px, py, d]) => {
        const x = px! / ratio, y = py! / ratio;
        window.scrollTo(0, Math.max(0, y - 200));
        const el = [...document.elementsFromPoint(x, y - window.scrollY)].find((e) => !e.closest("[data-unruly]") && !e.matches("[data-unruly], dialog, [popover]"));
        return `${Math.round(x)},${Math.round(y)} (${d}): ${el ? `${el.tagName.toLowerCase()}.${[...el.classList].slice(0, 4).join(".")} "${(el.textContent ?? "").trim().slice(0, 30)}"` : "nothing"}`;
      }), { points: change.where, ratio: scale }) : [];
      expect(change.changed, `only a handful of edge pixels may differ visibly (more than ${UNSEEN} levels); changed at:\n${at.join("\n")}`).toBeLessThanOrEqual(MAX_EDGE_PIXELS);
    });
  }
}
