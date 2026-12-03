// Tests for check-banned-words.mjs (D-210). Every example is built from parts, so this file never spells a banned
// word itself (the repository-wide test, tests/test_banned_terms.py, reads it too).
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { BANNED, breachesIn, scan } from "./check-banned-words.mjs";

const ESC = "esc" + "row";
const WAL = "wal" + "let";
const GUARANTEED = "guaran" + "teed";
const FUNDS = "fu" + "nds";
const SPLIT = "spl" + "it";
const SETTLEMENT = "settle" + "ment";

test("the list is the four words of CLAUDE.md constraint 1", () => {
  assert.deepEqual(BANNED, [ESC, WAL, `${GUARANTEED} ${FUNDS}`, `${SPLIT} ${SETTLEMENT}`]);
});

test("each word is caught in a sentence, in any case", () => {
  for (const words of [ESC, WAL.toUpperCase(), `${GUARANTEED} ${FUNDS}`, `${SPLIT[0].toUpperCase()}${SPLIT.slice(1)} ${SETTLEMENT}`]) {
    assert.equal(breachesIn(`"note": "Your money sits in ${words} until done"`).length, 1, words);
  }
});

test("a word inside an identifier or a string is caught", () => {
  const cases = [
    `const my${ESC[0].toUpperCase()}${ESC.slice(1)}Id = 1;`, // camelCase
    `export const ${WAL.toUpperCase()}_KEY = "x";`, // SCREAMING_CASE
    `t("pay.e-${WAL}s")`, // a prefix and a plural inside a key
    `"${ESC}ed": "Held"`, // a longer word
  ];
  for (const line of cases) assert.equal(breachesIn(line).length, 1, line);
});

test("a phrase is caught with any separator, or none, and across a line break", () => {
  const G = `${GUARANTEED[0].toUpperCase()}${GUARANTEED.slice(1)}`;
  const cases = [
    `${GUARANTEED}${FUNDS[0].toUpperCase()}${FUNDS.slice(1)}`, // camelCase
    `${GUARANTEED}_${FUNDS}`,
    `${SPLIT}-${SETTLEMENT}s`,
    `${SPLIT}.${SETTLEMENT}`,
    `<p>${G}\n        ${FUNDS} for every creator</p>`, // JSX text broken over two lines
    `${GUARANTEED}${FUNDS.slice(0, -1)}`, // the singular
  ];
  for (const text of cases) assert.equal(breachesIn(text).length, 1, JSON.stringify(text));
});

test("the line and column of a breach are reported", () => {
  assert.deepEqual(breachesIn(`{\n  "a": "fine",\n  "b": "the ${WAL}"\n}`), [{ line: 3, column: 13, words: WAL }]);
  assert.deepEqual(breachesIn(`${GUARANTEED}\n${FUNDS}`)[0], { line: 1, column: 1, words: `${GUARANTEED} ${FUNDS}` });
});

test("ordinary payment words pass", () => {
  for (const text of ["Marked as paid", "Confirmed received", "Split the deliverables", "Funds reach the creator directly", "settlement date", "guaranteed reply within a day", "walled garden"]) {
    assert.deepEqual(breachesIn(text), [], text);
  }
});

test("a scan reads every file it is given, skips files that are not text, and exempts only itself", () => {
  const root = mkdtempSync(join(tmpdir(), "banned-words-"));
  mkdirSync(join(root, "apps", "web", "src", "messages"), { recursive: true });
  mkdirSync(join(root, "scripts"));
  writeFileSync(join(root, "apps", "web", "src", "messages", "en.json"), `{\n  "pay": "Held in ${ESC}"\n}\n`);
  writeFileSync(join(root, "apps", "web", "clean.tsx"), "export const ok = 1;\n");
  writeFileSync(join(root, "apps", "web", "image.png"), Buffer.from([0x89, 0x50, 0x4e, 0x47, 0xff, 0xfe, 0x00]));
  writeFileSync(join(root, "scripts", "check-banned-words.mjs"), `const list = ["${WAL}"];\n`);
  writeFileSync(join(root, "scripts", "other.mjs"), `const list = ["${WAL}"];\n`);
  const files = ["apps/web/src/messages/en.json", "apps/web/clean.tsx", "apps/web/image.png", "scripts/check-banned-words.mjs", "scripts/other.mjs"];
  assert.deepEqual(scan(root, files), [`apps/web/src/messages/en.json:2:19: ${ESC}`, `scripts/other.mjs:1:16: ${WAL}`]);
});

test("the real frontend is read, the catalogue included, and has no breach", () => {
  const root = join(import.meta.dirname, "..");
  assert.deepEqual(scan(root), []);
});
