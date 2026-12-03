// The banned money words never reach a screen (CLAUDE.md constraint 1; docs/standards/frontend.md section 7; D-210).
// This service never holds or moves campaign money, so no word that implies it may appear in the message catalogue
// (apps/web/src/messages), in any component, or anywhere else in the frontend: apps/, packages/, tokens, prototypes,
// the 3D sources and these scripts. Every file git would commit is read (tracked, and untracked but not ignored, so a
// laptop sees what CI will), and any file that is not UTF-8 text (an image, a model) is skipped.
//
// Stricter than the repository-wide test (tests/test_banned_terms.py), which reads whole words on one line:
//   - a word inside an identifier or a string is caught in any case: camelCase, SCREAMING_CASE, a plural, a prefix;
//   - the two-word phrases are caught with any separator, or none (camelCase, snake_case, kebab-case, a dot),
//     and in a JSX text broken across two lines;
// (Examples are not spelled out here: the repository-wide test reads this file too.)
//   - there is no exception for a line that states the rule: in the frontend the rule is stated only here.
//
//   node scripts/check-banned-words.mjs            (from frontend/; exits 1 and lists every breach)
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// The rule's own list, all four on one line (the repository-wide test reads such a line as the rule stated):
// "escrow", "wallet", "guaranteed funds", "split settlement".
export const BANNED = ["escrow", "wallet", "guaranteed funds", "split settlement"];

// Between the words of a phrase: nothing, or any run of spaces, line breaks, underscores, hyphens or dots.
// A phrase ending in a plural is caught in the singular too: the meaning is the same. (The words are plain letters,
// so none needs escaping in the pattern.)
const SEPARATOR = "[\\s_.\\-]*";
const wordPattern = (word) => (word.length > 3 && word.endsWith("s") ? `${word.slice(0, -1)}s?` : word);
export const PATTERN = new RegExp(BANNED.map((phrase) => phrase.split(" ").map(wordPattern).join(SEPARATOR)).join("|"), "gi");

// Only these two files may name the words: this one, and its test, whose examples are built from parts anyway.
const HERE = fileURLToPath(import.meta.url);
export const EXEMPT = new Set(["scripts/check-banned-words.mjs", "scripts/check-banned-words.test.mjs"]);

/** Every breach in one text, with its 1-based line and column. */
export function breachesIn(text) {
  const found = [];
  for (const match of text.matchAll(PATTERN)) {
    const before = text.slice(0, match.index);
    const line = before.split("\n").length;
    const column = match.index - before.lastIndexOf("\n");
    found.push({ line, column, words: match[0].replace(/\s+/g, " ") });
  }
  return found;
}

/** The files git would commit under `root` (tracked, and untracked but not ignored), as paths relative to it. */
export function committableFiles(root) {
  const listed = execFileSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."], {
    cwd: root,
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  });
  return [...new Set(listed.split("\0").filter(Boolean))].sort();
}

const utf8 = new TextDecoder("utf-8", { fatal: true });

/** Every breach in the files under `root`, as "path:line:column: words" lines. */
export function scan(root, files = committableFiles(root)) {
  const breaches = [];
  for (const file of files) {
    if (EXEMPT.has(file.replaceAll("\\", "/"))) continue;
    let text;
    try {
      text = utf8.decode(readFileSync(join(root, file)));
    } catch {
      continue; // not UTF-8 text (an image, a model), or deleted but not yet committed
    }
    for (const breach of breachesIn(text)) breaches.push(`${file}:${breach.line}:${breach.column}: ${breach.words}`);
  }
  return breaches;
}

if (process.argv[1] && resolve(process.argv[1]) === HERE) {
  const root = resolve(HERE, "..", "..");
  const files = committableFiles(root);
  // A check that read nothing would pass while checking nothing (testing.md section 2).
  if (!files.some((file) => file.endsWith("apps/web/src/messages/en.json"))) {
    console.error(`the message catalogue was not among the ${files.length} files read from ${root}`);
    process.exit(1);
  }
  const breaches = scan(root, files);
  if (breaches.length > 0) {
    console.error(`Banned money words (CLAUDE.md constraint 1, frontend.md section 7), ${breaches.length} found:`);
    for (const line of breaches) console.error(`  ${line}`);
    console.error("This service never holds or moves money. Say what happened instead: marked as paid, confirmed received.");
    process.exit(1);
  }
  console.log(`No banned money word in the ${files.length} frontend files read (${relative(process.cwd(), root) || "."}).`);
}
