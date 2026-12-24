import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";

// Two rules of docs/standards/frontend.md that no linter checked, so both had slipped (review of pull request #180).
const src = join(import.meta.dirname, "..");
const files = (dir: string, end: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(join(dir, e.name), end) : e.name.endsWith(end) ? [join(dir, e.name)] : []));

// Section 8: "a raw value in a component fails lint". Type sizes come from the scale (text-callout, text-title-2). These files held
// raw sizes before the check existed; a number here may only go down, and a file not listed may hold none.
const RAW_SIZES_LEFT: Record<string, number> = {
  "app/app/[...slug]/page.tsx": 1, "app/app/deals/page.tsx": 3, "app/app/page.tsx": 2, "app/design/catalogue.tsx": 1, "app/sign-in/sign-in-flow.tsx": 2,
  "components/deals/deal-card.tsx": 1, "components/deals/stage-column.tsx": 1, "components/today/all-clear.tsx": 1, "components/today/attention-row.tsx": 2,
  "components/today/first-run.tsx": 1, "components/today/next-deadline.tsx": 2, "components/today/payment-gauge.tsx": 1, "components/today/stat-card.tsx": 4,
  "components/ui/button.tsx": 1, "components/ui/choice-group.tsx": 1, "components/ui/initials.tsx": 1, "components/ui/text-field.tsx": 2,
};

test("no component types a font size as a raw value, in a class or a style, beyond the ones still to be moved to the scale", () => {
  const found: Record<string, number> = {};
  for (const file of files(src, ".tsx")) {
    const count = readFileSync(file, "utf8").match(/\btext-\[[\d.]+(px|rem|em)\]|\bfontSize:/g)?.length ?? 0;
    if (count > 0) found[relative(src, file).split(sep).join("/")] = count;
  }
  assert.deepEqual(found, RAW_SIZES_LEFT);
});

test("no message carries layout: no arrows, no doubled spaces, no separator at either end", () => {
  const bad: string[] = [];
  const walk = (node: object, path: string) => {
    for (const [key, value] of Object.entries(node)) {
      const at = `${path}.${key}`;
      if (typeof value === "object" && value !== null) walk(value, at);
      // en.json's common.dot is the one shared separator between two facts on a line
      else if (at !== "en.json.common.dot" && /[→←›»]|\s{2,}|^[\s·|/]|[\s·|/]$/.test(String(value))) bad.push(at);
    }
  };
  for (const file of files(join(src, "messages"), ".json")) walk(JSON.parse(readFileSync(file, "utf8")) as object, relative(join(src, "messages"), file));
  assert.deepEqual(bad, []);
});
