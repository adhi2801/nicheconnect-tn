import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { BROWSER_TIME_LIMIT_MS, REFRESH_BROWSER_TIME_LIMIT_MS, REFRESH_FIRST_TRY_MS, REFRESH_SECOND_TRY_MS, SERVER_TIME_LIMIT_MS, createApi, fetchWithin, isTimeLimit } from "@colyv/api";
// Not part of the package's public face (callers use fetchWithin), so read from its file.
import { withTimeLimit } from "../../../../packages/api/src/time-limit.ts";
import { askBackend, askToRenew, backendUrl, unanswered } from "./server/backend.ts";

// A call with no signed address, as a server with no keys makes.
const bare = (path: string) => ({ url: `${backendUrl()}${path}`, headers: new Headers() });

// Settles only when `signal` aborts, as a real fetch does, and at once if it already has.
const untilAborted = (signal: AbortSignal | null | undefined): Promise<never> =>
  new Promise((_, reject) => {
    if (signal?.aborted) reject(signal.reason);
    else signal?.addEventListener("abort", () => reject(signal.reason), { once: true });
  });

// A fetch that never answers on its own.
const neverAnswers = (seen: Request[] = []) => (request: Request): Promise<Response> => {
  seen.push(request);
  return untilAborted(request.signal);
};

test("the server gives up before the browser does, and the browser within ten seconds", () => {
  assert.equal(BROWSER_TIME_LIMIT_MS, 10_000);
  assert.ok(SERVER_TIME_LIMIT_MS < BROWSER_TIME_LIMIT_MS);
});

test("a renewal waits far longer than other calls, and the browser longer than the server, so its new cookie always arrives", () => {
  const bothTries = REFRESH_FIRST_TRY_MS + REFRESH_SECOND_TRY_MS;
  assert.ok(bothTries >= 3 * SERVER_TIME_LIMIT_MS);
  assert.ok(REFRESH_BROWSER_TIME_LIMIT_MS >= bothTries + 10_000);
  // The backend takes a used token once more within 30 seconds (D-264): the second try must be there well before.
  assert.ok(REFRESH_FIRST_TRY_MS <= 15_000);
});

// Runs `work` against a backend that treats each call in turn as `turns` says, and gives back the bodies it was sent.
async function against(turns: ("silent" | "cut" | number)[], work: () => Promise<void>): Promise<string[]> {
  const sent: string[] = [];
  const server = createServer((req, res) => {
    let body = "";
    req.on("data", (part) => (body += part));
    req.on("end", () => {
      const turn = turns[sent.push(body) - 1];
      if (turn === "cut") req.socket.destroy();
      else if (typeof turn === "number") res.writeHead(turn).end("{}");
    });
  });
  await new Promise<void>((resolve) => server.listen(0, resolve));
  process.env.API_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    await work();
  } finally {
    server.closeAllConnections();
    server.close();
    delete process.env.API_URL;
  }
  return sent;
}
const renew = (): Promise<Response> => askToRenew(bare("/api/v1/auth/refresh"), { refresh_token: "same" }, 300, 300);

for (const lost of ["silent", "cut"] as const) {
  test(`a renewal whose answer was lost (${lost}) is sent once more, the same`, async () => {
    const sent = await against([lost, 200], async () => assert.equal((await renew()).status, 200));
    assert.deepEqual(sent, ['{"refresh_token":"same"}', '{"refresh_token":"same"}']);
  });
}

for (const answer of [200, 401, 503]) {
  test(`a renewal that was answered ${answer} is never sent again`, async () => {
    const sent = await against([answer, 200], async () => assert.equal((await renew()).status, answer));
    assert.equal(sent.length, 1);
  });
}

test("a renewal is given up after two silences, never sent a third time", async () => {
  const sent = await against(["silent", "silent", 200], async () => assert.rejects(renew(), isTimeLimit));
  assert.equal(sent.length, 2);
});

test("a backend that sends its headers and then stalls is cut off by the same limit, not left to hang", async () => {
  const server = createServer((_req, res) => {
    res.writeHead(200, { "content-type": "application/json" });
    res.write("{"); // the rest never comes
  });
  await new Promise<void>((resolve) => server.listen(0, resolve));
  process.env.API_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    await assert.rejects(askBackend(bare("/api/v1/auth/refresh"), {}, 50), (error: unknown) => isTimeLimit(error) && unanswered(error).status === 504);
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
    assert.equal((await askBackend(bare("/api/v1/auth/logout"), {})).status, 204);
  } finally {
    server.close();
    delete process.env.API_URL;
  }
});

// Holds `work`'s signal so a test can look at it after the work has ended.
const keepSignal = (kept: AbortSignal[]) => async (signal: AbortSignal): Promise<string> => {
  kept.push(signal);
  return "answered";
};

test("a time limit aborts as a time limit once its time is up", async () => {
  const kept: AbortSignal[] = [];
  await assert.rejects(
    withTimeLimit(20, (signal) => {
      kept.push(signal);
      return new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason), { once: true }));
    }),
    (error: unknown) => isTimeLimit(error),
  );
  assert.equal(kept[0]?.aborted, true);
});

test("an outer abort passes through at once, with its own reason, never as a time limit", async () => {
  const outer = new AbortController();
  const kept: AbortSignal[] = [];
  const running = withTimeLimit(60_000, (signal) => {
    kept.push(signal);
    return new Promise((_, reject) => signal.addEventListener("abort", () => reject(signal.reason), { once: true }));
  }, outer.signal);
  outer.abort(new DOMException("left the page", "AbortError"));
  await assert.rejects(running, (error: unknown) => !isTimeLimit(error));

  const already = new AbortController();
  already.abort(new DOMException("gone", "AbortError"));
  await withTimeLimit(60_000, keepSignal(kept), already.signal);
  assert.equal(kept[1]?.aborted, true);
});

// The fault behind main's red CI on 9 December 2026 (D-219): each limit's timer ran on after its request had ended.
// The node:test runner holds timers of its own, so each test counts the timers pending before and after.
const timersPending = (): number => process.getActiveResourcesInfo().filter((kind) => kind === "Timeout").length;

test("a limit's timer stops once its work has ended, whether it answered or failed", async () => {
  const before = timersPending();
  const kept: AbortSignal[] = [];
  assert.equal(await withTimeLimit(60_000, keepSignal(kept)), "answered");
  await assert.rejects(withTimeLimit(60_000, () => Promise.reject(new TypeError("fetch failed"))), TypeError);
  assert.equal(timersPending(), before);
  assert.equal(kept[0]?.aborted, false);
});

test("an outer signal holds no listener once the work has ended", async () => {
  const outer = new AbortController();
  const kept: AbortSignal[] = [];
  await withTimeLimit(60_000, keepSignal(kept), outer.signal);
  outer.abort(new DOMException("left the page", "AbortError"));
  assert.equal(kept[0]?.aborted, false);
});

// Stands in for the network, restoring the real fetch afterwards.
async function withFetch<T>(fake: typeof globalThis.fetch, run: () => Promise<T>): Promise<T> {
  const real = globalThis.fetch;
  globalThis.fetch = fake;
  try {
    return await run();
  } finally {
    globalThis.fetch = real;
  }
}

test("every way the website asks leaves no timer running once the answer is read", async () => {
  const answer = () => Promise.resolve(new Response(JSON.stringify({ items: [] }), { status: 200, headers: { "content-type": "application/json" } }));
  const before = timersPending();
  // The browser's own routes (the sign-in code check, the renewal) and the website's server calling the backend.
  await withFetch(answer, async () => {
    assert.equal((await fetchWithin(REFRESH_BROWSER_TIME_LIMIT_MS, "http://web.test/api/session/refresh", { method: "POST" })).status, 200);
    assert.equal((await askBackend(bare("/api/v1/auth/refresh"), {})).status, 200);
  });
  // The typed client, and the call it sends again after a renewed sign-in.
  let first = true;
  const send = (): Promise<Response> => {
    if (!first) return answer();
    first = false;
    return Promise.resolve(new Response(null, { status: 401 }));
  };
  const api = createApi("http://api.test", () => "old", async () => "new", { timeLimitMs: 60_000, fetch: send });
  assert.deepEqual((await api.GET("/api/v1/me/attention")).data, { items: [] });
  // A request that fails leaves none either.
  await withFetch(() => Promise.reject(new TypeError("fetch failed")), async () => {
    await assert.rejects(fetchWithin(BROWSER_TIME_LIMIT_MS, "http://web.test/api/session/verify"), TypeError);
  });
  assert.equal(timersPending(), before);
});

test("the typed client reads the whole answer inside its limit, so a body that stalls is cut off too", async () => {
  // As a real fetch does, the body fails with the signal's reason when the request is aborted.
  const stalls = (request: Request): Promise<Response> => {
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode("{"));
        request.signal.addEventListener("abort", () => controller.error(request.signal.reason), { once: true });
      },
    });
    return Promise.resolve(new Response(body, { status: 200, headers: { "content-type": "application/json" } }));
  };
  const api = createApi("http://api.test", () => null, undefined, { timeLimitMs: 30, fetch: stalls });
  await assert.rejects(api.GET("/api/v1/me/attention"), (error: unknown) => isTimeLimit(error));
});

test("leaving the page while a request is out ends it at once, as a lost request, never as a time limit", async () => {
  // Through both real callers: the typed client and fetchWithin each pass the caller's own signal on.
  const left = new AbortController();
  const api = createApi("http://api.test", () => null, undefined, { timeLimitMs: 60_000, fetch: neverAnswers() });
  const asked = api.GET("/api/v1/me/attention", { signal: left.signal });
  const fetched = withFetch((_input, init) => untilAborted(init?.signal), () =>
    fetchWithin(60_000, "http://web.test/api/session/refresh", { method: "POST", signal: left.signal }),
  );
  const leftThePage = (error: unknown): boolean => error instanceof DOMException && error.name === "AbortError" && !isTimeLimit(error);
  const both = Promise.all([assert.rejects(asked, leftThePage), assert.rejects(fetched, leftThePage)]);
  left.abort(new DOMException("left the page", "AbortError"));
  await both;
});

test("an answer read whole drops the headers that described its bytes on the wire, and keeps the rest", async () => {
  const sent = new Response("{}", { status: 201, statusText: "Créé", headers: { "content-encoding": "gzip", "content-length": "20", "set-cookie": "a=1", "content-type": "application/json" } });
  const read = await withFetch(() => Promise.resolve(sent), () => fetchWithin(1_000, "http://web.test/x"));
  assert.equal(read.status, 201);
  assert.equal(read.headers.get("content-encoding"), null);
  assert.equal(read.headers.get("content-length"), null);
  assert.equal(read.headers.get("content-type"), "application/json");
  assert.equal(await read.text(), "{}");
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
