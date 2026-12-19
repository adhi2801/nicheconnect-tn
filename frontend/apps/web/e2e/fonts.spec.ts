import { expect, test, type Page } from "@playwright/test";

// The faces each page actually draws with, read from the browser (D-224: Plus Jakarta Sans for display, Inter for
// text, JetBrains Mono for figures and codes). From 30 October to 14 December 2026 every page fell through to the
// system face because globals.css named token variables that no longer existed, and no test noticed; the unit test
// in src/lib/css-vars.test.ts checks the names, this checks what a person sees.

/** The first family the browser will use for an element, as the computed style lists it. */
async function firstFamily(page: Page, selector: string, makeIt = false) {
  return page.evaluate(
    ({ selector, makeIt }) => {
      let element = document.querySelector(selector);
      if (!element && makeIt) {
        element = document.createElement("span");
        element.className = selector.replace(/^\./, "");
        document.body.append(element);
      }
      if (!element) throw new Error(`nothing matches ${selector}`);
      return getComputedStyle(element).fontFamily.split(",")[0]?.trim().replace(/^"|"$/g, "") ?? "";
    },
    { selector, makeIt },
  );
}

for (const path of ["/", "/sign-in"]) {
  test(`${path}: text in Inter, headings in Plus Jakarta Sans, figures in JetBrains Mono`, async ({ page }) => {
    await page.goto(path);
    expect(await firstFamily(page, "body")).toMatch(/Inter/);
    expect(await firstFamily(page, "h1")).toMatch(/Plus Jakarta Sans/);
    expect(await firstFamily(page, ".font-mono", true)).toMatch(/JetBrains Mono/);
    // Asked for is not drawn: the face's file must have arrived too.
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    expect(await page.evaluate(() => document.fonts.check('16px "Inter"') && document.fonts.check('600 32px "Plus Jakarta Sans"'))).toBe(true);
  });
}
