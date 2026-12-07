import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { BROWSER_TIME_LIMIT_MS, REFRESH_BROWSER_TIME_LIMIT_MS, REFRESH_SERVER_TIME_LIMIT_MS, SERVER_TIME_LIMIT_MS, createApi, isTimeLimit, timeLimited } from "@colyv/api";
import { askBackend, unanswered } from "./server/backend.ts";

// A fetch that never answers on its own: it settles only when the request's signal aborts, as a real fetch does.
const neverAnswers = (seen: Request[] = []) => (request: Request): Promise<Response> => {
  seen.push(request);
  return new Promise((_, reject) => request.signal.addEventListener("abort", () => reject(request.signal.reason), { once: true }));
};

test("the server gives up before the browser does, and the browser within ten seconds", () => {
  assert.equal(BROWSER_TIME_LIMIT_MS, 10_000);
  assert.ok(SERVER_TIME_LIMIT_MS < BROWSER_TIME_LIMIT_MS);
});

test("a renewal waits far longer than other calls, and the browser longer than the server, so its new cookie always arrives", () => {
  assert.ok(REFRESH_SERVER_TIME_LIMIT_MS >= 3 * SERVER_TIME_LIMIT_MS);
  assert.ok(REFRESH_BROWSER_TIME_LIMIT_MS >= REFRESH_SERVER_TIME_LIMIT_MS + 10_000);
});

test("a backend that sends its headers and then stalls is cut off by the same limit, not left to hang", async () => {
  const server = createServer((_req, res) => {
    res.writeHead(200, { "content-type": "application/json" });
    res.write("{"); // the rest never comes
  });
  await new Promise<void>((resolve) => server.listen(0, resolve));
  process.env.API_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    await assert.rejects(askBackend("/api/v1/auth/refresh", new Headers(), {}, 50), (error: unknown) => isTimeLimit(error) && unanswered(error).status === 504);
  } finally {
    server.closeAllConnections();
    server.close();
    delete process.env.API_URL;
  }
});

test("an answer with no body, such as a 204, comes back whole", async () => {
  const server = createServer((_req, res) => { res.writeHead(204); res.end(); });
  await new Promise<void>((resolve) => server.listen(0, resolve));
  process.env.API_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    assert.equal((await askBackend("/api/v1/auth/logout", new Headers(), {})).status, 204);
  } finally {
    server.close();
    delete process.env.API_URL;
  }
});

test("a time-limited signal aborts as a time limit once its time is up", async () => {
  const signal = timeLimited(20);
  assert.equal(signal.aborted, false);
  await new Promise((resolve) => setTimeout(resolve, 60));
  assert.equal(signal.aborted, true);
  assert.equal(isTimeLimit(signal.reason), true);
});

test("an outer abort passes through at once, with its own reason, never as a time limit", () => {
  const outer = new AbortController();
  const signal = timeLimited(60_000, outer.signal);
  outer.abort(new DOMException("left the page", "AbortError"));
  assert.equal(signal.aborted, true);
  assert.equal(isTimeLimit(signal.reason), false);

  const already = new AbortController();
  already.abort(new DOMException("gone", "AbortError"));
  assert.equal(timeLimited(60_000, already.signal).aborted, true);
});

test("only a time limit counts as one: a lost connection does not", () => {
  assert.equal(isTimeLimit(new DOMException("slow", "TimeoutError")), true);
  assert.equal(isTimeLimit(new TypeError("fetch failed")), false);
  assert.equal(isTimeLimit("TimeoutError"), false);
  assert.equal(isTimeLimit(undefined), false);
});

test("a call that never gets an answer fails as a time limit instead of waiting for ever", async () => {
  const api = createApi("http://api.test", () => null, undefined, { timeLimitMs: 30, fetch: neverAnswers() });
  const started = Date.now();
  await assert.rejects(api.GET("/api/v1/me/attention"), (error: unknown) => isTimeLimit(error));
  assert.ok(Date.now() - started < 2_000);
});

test("the call sent again after a renewed sign-in has a time limit of its own", async () => {
  const seen: Request[] = [];
  let first = true;
  const send = (request: Request): Promise<Response> => {
    if (first) {
      first = false;
      seen.push(request);
      return Promise.resolve(new Response(null, { status: 401 }));
    }
    return neverAnswers(seen)(request);
  };
  const api = createApi("http://api.test", () => "old", async () => "new", { timeLimitMs: 30, fetch: send });
  await assert.rejects(api.GET("/api/v1/me/attention"), (error: unknown) => isTimeLimit(error));
  assert.equal(seen.length, 2);
  assert.equal(seen[1].headers.get("Authorization"), "Bearer new");
});

test("an answer in time is returned as usual", async () => {
  const send = () => Promise.resolve(new Response(JSON.stringify({ items: [] }), { status: 200, headers: { "content-type": "application/json" } }));
  const api = createApi("http://api.test", () => null, undefined, { timeLimitMs: 1_000, fetch: send });
  const { data } = await api.GET("/api/v1/me/attention");
  assert.deepEqual(data, { items: [] });
});

test("the website's server answers a slow backend with 504, and an unreachable one as busy", async () => {
  const slow = unanswered(new DOMException("slow", "TimeoutError"));
  assert.equal(slow.status, 504);
  assert.equal((await slow.json()).code, "backend_timeout");
  const gone = unanswered(new TypeError("fetch failed"));
  assert.equal(gone.status, 503);
  assert.equal(gone.headers.get("retry-after"), "5");
});
