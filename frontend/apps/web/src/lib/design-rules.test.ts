import { strict as assert } from "node:assert";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { DESIGNS } from "../design/registry.ts";
import { SLOTS } from "../design/slots.ts";

// The rules that keep a design from affecting the website around it (HD-002, frontend/design/website-plan.md section 3), checked on
// the source. The browser test e2e/design-slots.spec.ts checks the same promise on the rendered page. Each rule is a function with its
// own failing cases below, so no rule can pass merely because there was nothing to scan (review finding M6).

const SRC = join(import.meta.dirname, "..");
const files = (dir: string): string[] =>
  !existsSync(dir) ? [] : readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
const code = (paths: string[]) => paths.filter((p) => /\.(tsx?|css)$/.test(p) && !p.endsWith(".test.ts"));

/** What a design's file does that could reach outside its slot. Empty means it keeps to its box. */
export function designProblems(path: string, text: string): string[] {
  const found: string[] = [];
  if (path.endsWith(".css") && !path.endsWith(".module.css")) found.push("a global stylesheet (use a CSS module)");
  if (/import\s+["'][^"']+(?<!\.module)\.css["']/.test(text)) found.push("imports a global stylesheet");
  if (/:global\b/.test(text)) found.push(":global reaches outside the design");
  if (/<style\b/.test(text)) found.push("a style tag styles the whole page");
  if (/\bdocument\b/.test(text)) found.push("touches the document, outside its own box");
  if (/\bwindow\.(?!matchMedia\b|requestAnimationFrame\b|cancelAnimationFrame\b|devicePixelRatio\b)/.test(text)) found.push("touches the window (scrolling, history, listeners)");
  if (/\bpopover\b|showModal|showPopover|requestFullscreen|<dialog\b/.test(text)) found.push("opens the top layer, which no slot can hold");
  return found;
}

test("the design rules catch what they promise to catch", () => {
  const cases: [string, string][] = [
    ["art/x/a.css", ".a { color: red }"],
    ["art/x/a.tsx", 'import "./theme.css";'],
    ["art/x/a.module.css", ":global(body) { margin: 0 }"],
    ["art/x/a.tsx", "<style>{`body{}`}</style>"],
    ["art/x/a.tsx", "const d = document; d.body.style.overflow = 'hidden';"],
    ["art/x/a.tsx", "window.scrollTo(0, 0);"],
    ["art/x/a.tsx", 'window.addEventListener("wheel", f);'],
    ["art/x/a.tsx", '<div popover="manual" />'],
    ["art/x/a.tsx", "ref.current.showModal();"],
    ["art/x/a.tsx", "<dialog open />"],
  ];
  for (const [path, text] of cases) assert.notDeepEqual(designProblems(path, text), [], `should be caught: ${path}: ${text}`);
  // And what a well-behaved design does passes.
  assert.deepEqual(designProblems("art/x/scene.tsx", 'import styles from "./scene.module.css";\nconst still = window.matchMedia("(prefers-reduced-motion: reduce)");\nrequestAnimationFrame(draw);'), []);
  assert.deepEqual(designProblems("art/x/scene.module.css", ".scene { width: 100%; height: 100%; }"), []);
});

test("every design file keeps to its box", () => {
  for (const path of files(join(SRC, "design", "art"))) assert.deepEqual(designProblems(path, readFileSync(path, "utf8")), [], relative(SRC, path));
});

test("the registry takes designs only from src/design/art, where the rules above are applied", () => {
  const registry = readFileSync(join(SRC, "design", "registry.ts"), "utf8");
  const sources = [...registry.matchAll(/^import\s+(?!type\b)[^"']*["']([^"']+)["']/gm)].map((m) => m[1] ?? "");
  for (const source of sources) assert.match(source, /^\.\/art\//, `registry.ts imports ${source}: a design lives in src/design/art/`);
  for (const id of Object.keys(DESIGNS)) assert.ok(id in SLOTS, `${id} is not a slot in src/design/slots.ts`);
});

test("every slot's box has a height of its own, so it is never empty space of no size", () => {
  // The box is contained (contain: size), so it takes no height from what is inside: its size must say one.
  for (const [id, slot] of Object.entries(SLOTS)) assert.match(slot.size, /(^|\s)(aspect-|h-)/, `${id}: give it an aspect ratio or a height`);
});

/** Sizing classes a page put on a slot, which belong in slots.ts instead; and a className that is not a plain string cannot be checked. */
export function slotSizingProblems(text: string): string[] {
  const found: string[] = [];
  const sizing = /^!?(?:[a-z]+:)*(?:h|w|min-h|min-w|max-h|max-w|size|aspect)-/;
  for (const [tag] of text.matchAll(/<DesignSlot\b[^>]*>/g)) {
    if (/className=\{/.test(tag)) found.push("className must be a plain string so its classes can be checked");
    const classes = /className="([^"]*)"/.exec(tag)?.[1] ?? "";
    for (const c of classes.split(/\s+/)) if (sizing.test(c)) found.push(`move ${c} into the slot's size in src/design/slots.ts`);
  }
  return found;
}

test("a page never sizes a slot: its size lives in slots.ts", () => {
  assert.notDeepEqual(slotSizingProblems('<DesignSlot id="home.hero" className="h-40 rounded-xl" />'), []);
  assert.notDeepEqual(slotSizingProblems('<DesignSlot id="home.hero" className={big ? "h-96" : ""} />'), []);
  assert.deepEqual(slotSizingProblems('<DesignSlot id="home.hero" optional className="rounded-[1.5rem]" />'), []);
  let seen = 0;
  for (const path of code(files(SRC))) {
    const text = readFileSync(path, "utf8");
    seen += [...text.matchAll(/<DesignSlot\b/g)].length;
    assert.deepEqual(slotSizingProblems(text), [], relative(SRC, path));
  }
  assert.ok(seen >= 5, "the check found the slots it guards");
});

test("the public site's parts take every colour from the tokens", () => {
  const raw = /#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab|lab|lch)\(|\b(?:bg|text|border|fill|stroke|from|to|via|ring|outline|shadow|decoration|caret|accent)-(?:white|black|(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3})\b/;
  assert.match("bg-[#ffffff]", raw);
  assert.match("text-zinc-500", raw);
  assert.doesNotMatch("bg-lime text-on-lime bg-surface", raw, "our own token names are not raw colours");
  const parts = code([
    ...files(join(SRC, "components", "site")),
    ...files(join(SRC, "components", "home")),
    ...files(join(SRC, "design")).filter((p) => !p.includes(`${join("design", "art")}`)),
    join(SRC, "app", "page.tsx"),
  ]);
  assert.ok(parts.length >= 5, "the check found the files it guards");
  for (const path of parts) {
    const found = readFileSync(path, "utf8").match(raw);
    assert.equal(found, null, `${relative(SRC, path)}: ${found?.[0]} is a raw colour; use a token (tokens/tokens.json)`);
  }
});
