import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Lives in src/lib only because the unit-test command reads src/lib/*.test.ts; it checks the stylesheet.
//
// A var() with no fallback that names a variable nothing defines makes its whole declaration invalid, so the
// browser drops it: globals.css read --f-sans and --f-numeric, which the tokens dropped in 3bc70b5 (30 October
// 2026), and from then until 14 December 2026 no page showed Inter or JetBrains Mono, only the system face.
// So every var() the stylesheet reads must be defined by something the browser actually receives: the tokens'
// :root, a plain rule in globals.css, or a next/font variable whose class is on <html>. Names inside Tailwind's
// `@theme inline` block are not emitted as variables, and a name in a comment defines nothing. Known limit: a name
// defined only under a narrower selector (a theme or a section) counts as defined everywhere; the browser test
// in e2e/fonts.spec.ts is what proves the faces a page actually draws.
const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const withoutComments = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, "");
const withoutThemeInline = (css: string) => css.replace(/@theme\s+inline\s*\{[\s\S]*?\n\}/g, "");
const names = (text: string, pattern: RegExp) => [...text.matchAll(pattern)].map((m) => m[1] ?? "").filter(Boolean);

const globals = withoutComments(read("../app/globals.css"));
const tokens = withoutComments(read("../../../../packages/tokens/tokens.css"));
const layout = read("../app/layout.tsx");

// next/font variables count only when the font's class is put on <html>.
const fontVariables = [...layout.matchAll(/const (\w+) = \w+\(\{[^}]*variable:\s*"(--[\w-]+)"/g)];
const htmlClass = layout.match(/<html[^>]*className=\{`([^`]*)`\}/)?.[1] ?? "";
const fontsOnHtml = fontVariables.filter(([, name]) => htmlClass.includes(`\${${name}.variable}`)).map((m) => m[2] ?? "");

const defined = new Set<string>([
  ...names(tokens, /(--[\w-]+)\s*:/g),
  ...names(withoutThemeInline(globals), /(--[\w-]+)\s*:/g),
  ...fontsOnHtml,
]);
const used = [...new Set(names(globals, /var\(\s*(--[\w-]+)/g))];

test("the files are read, not empty", () => {
  assert.ok(defined.has("--f-ui"), "tokens read");
  assert.deepEqual(fontsOnHtml.sort(), ["--font-inter", "--font-jakarta", "--font-jetbrains"], "next/font classes on <html>");
  assert.ok(used.length >= 10, `${used.length} variables used`);
});

test("every variable the stylesheet reads is defined by something the browser receives", () => {
  const missing = used.filter((name) => !defined.has(name));
  assert.deepEqual(missing, [], `globals.css reads variables nothing defines: ${missing.join(", ")}`);
});

test("the display font token is the Heritage look's face (D-224)", () => {
  assert.match(tokens, /--f-display:\s*"Plus Jakarta Sans",/);
});
