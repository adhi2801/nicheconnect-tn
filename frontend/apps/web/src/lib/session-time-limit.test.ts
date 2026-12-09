import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// session.ts opens a BroadcastChannel to tell the person's other tabs, and an open channel keeps Node running after the
// tests end. Loaded with none, as on a browser without one, which session.ts already allows for.
Reflect.deleteProperty(globalThis, "BroadcastChannel");
const { verifyCode } = await import("./auth.ts");
const { getSessionState, renewSession } = await import("./session.ts");

// The two requests the sign-in page sends itself, through their real callers (D-219). The fault that turned main red on
// 9 December 2026 was the renewal's limit running on for 45 seconds after its answer; the node:test runner holds timers
// of its own, so each test counts the timers pending before and after.
const timersPending = (): number => process.getActiveResourcesInfo().filter((kind) => kind === "Timeout").length;

async function withFetch<T>(answer: () => Response, run: () => Promise<T>): Promise<{ result: T; sent: RequestInit[] }> {
  const real = globalThis.fetch;
  const sent: RequestInit[] = [];
  globalThis.fetch = (_input: string | URL | Request, init?: RequestInit) => {
    sent.push(init ?? {});
    return Promise.resolve(answer());
  };
  try {
    return { result: await run(), sent };
  } finally {
    globalThis.fetch = real;
  }
}

const json = (body: unknown, status: number): Response => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

test("renewing a sign-in leaves no timer running once its answer is read", async () => {
  const before = timersPending();
  // A refused cookie signs the person out, so no renewal is scheduled after it either.
  const { result, sent } = await withFetch(() => json({ code: "invalid_token" }, 401), () => renewSession());
  assert.equal(result, false);
  assert.equal(getSessionState().status, "signedOut");
  assert.equal(sent.length, 1);
  assert.ok(sent[0]?.signal instanceof AbortSignal, "the renewal is sent with a time limit");
  assert.equal(sent[0]?.signal?.aborted, false);
  assert.equal(timersPending(), before);
});

test("checking a login code leaves no timer running once its answer is read", async () => {
  const before = timersPending();
  // A wrong code: no session starts, so nothing else sets a timer.
  const { result, sent } = await withFetch(() => json({ code: "otp_invalid" }, 400), () => verifyCode({ phone: "+919000000001", code: "000000", role: "creator" }));
  assert.deepEqual({ ok: result.ok, kind: result.ok ? undefined : result.kind }, { ok: false, kind: "invalid_code" });
  assert.equal(sent.length, 1);
  assert.ok(sent[0]?.signal instanceof AbortSignal, "the code check is sent with a time limit");
  assert.equal(timersPending(), before);
});

// Every request the website sends goes through fetchWithin or the typed client, so none can set a limit and forget to stop
// it. The one bare fetch is the sign-out's, which has no limit on purpose (session.ts, signOut).
const sources = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.tsx?$/.test(entry.name) && !entry.name.endsWith(".test.ts") ? [path] : [];
  });

test("no request in the website's code is sent with a limit of its own making", () => {
  const files = sources(join(import.meta.dirname, ".."));
  assert.ok(files.length > 20, "the website's source files are found");
  const bare: string[] = [];
  for (const file of files) {
    readFileSync(file, "utf8").split("\n").forEach((line, index) => {
      if (/(^|[^\w.])fetch\(|AbortSignal\.timeout|new AbortController/.test(line)) bare.push(`${file.slice(file.indexOf("src"))}:${index + 1}`);
    });
  }
  assert.deepEqual(bare.map((where) => where.replaceAll("\\", "/").replace(/:\d+$/, "")), ["src/lib/session.ts"]);
});
