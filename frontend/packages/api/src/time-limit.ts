/**
 * Every request gives up after a set time, so no spinner runs forever (docs/standards/frontend.md section 5).
 *
 * A person's attention holds for about 10 seconds before they decide something is wrong (Jakob Nielsen, "Response Times:
 * The 3 Important Limits", Nielsen Norman Group, 1993, re-read 7 December 2026), so the browser waits at most that long for
 * each request. A whole action can take longer: a request refused as signed-out waits for the renewal, then is sent again
 * with a limit of its own. The website's own server, calling the backend on the browser's behalf, waits less, so it can
 * still answer in time. The backend's slowest statement is cut at 5 seconds (`db_statement_timeout_ms`), well inside both.
 *
 * On browsers without abort reasons (Chrome before 98, Safari before 15.4), a time limit reads as a lost connection: the
 * request still ends, only the words differ.
 */
export const BROWSER_TIME_LIMIT_MS = 10_000;
export const SERVER_TIME_LIMIT_MS = 8_000;

/**
 * Renewing a sign-in is the exception. The backend swaps the refresh token as it answers, so a lost answer loses the new
 * token. It takes the old one once more within 30 seconds (D-264); later than that it reads as a stolen copy, and the
 * login ends on every device. So the website's server gives up on the first try early enough for a second to land inside
 * those 30 seconds, and waits longer for the second, which is the last. The browser waits longer than both together, so
 * it never gives up on the server's answer, which carries the new cookie. If both answers are lost, the login may still
 * end. They are still limits: a backend that never answers ends
 * in words, not a skeleton for ever.
 */
export const REFRESH_FIRST_TRY_MS = 12_000;
export const REFRESH_SECOND_TRY_MS = 20_000;
export const REFRESH_BROWSER_TIME_LIMIT_MS = 45_000;

/** The name a time limit's abort carries, so a caller can tell "too slow" from "no connection". */
export const TIME_LIMIT = "TimeoutError";

/**
 * A limit's signal, and `done`, which stops its timer once the work it bounds has ended. A timer left running after its
 * request had ended (up to 45 seconds, for the renewal) went with Lighthouse's back-forward cache check crashing on the
 * sign-in page in 6 runs of 8, which turned `main`'s CI red; stopping it ended the crashes, shown by experiment (D-219).
 * Internal, so no caller can start a limit and forget to stop it.
 */
type TimeLimit = { signal: AbortSignal; done: () => void };

/** Aborts after `ms`, or as soon as `outer` aborts, whichever comes first. Written without `AbortSignal.any`, which
 *  older phones lack, and without `AbortSignal.timeout`, whose timer nobody can stop. */
function startTimeLimit(ms: number, outer?: AbortSignal | null): TimeLimit {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const done = (): void => {
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
    outer?.removeEventListener("abort", passOn);
  };
  const end = (reason: unknown): void => {
    done();
    controller.abort(reason);
  };
  function passOn(): void {
    end(outer?.reason);
  }
  if (outer?.aborted) {
    end(outer.reason);
  } else {
    timer = setTimeout(() => end(new DOMException(`No answer within ${ms} ms`, TIME_LIMIT)), ms);
    outer?.addEventListener("abort", passOn, { once: true });
  }
  return { signal: controller.signal, done };
}

/** Runs `work` with a signal that aborts after `ms` (or when `outer` does), and stops the timer as soon as `work` has
 *  ended, answered or failed. Only what `work` awaits is inside the limit, so it must read the whole answer itself
 *  (`wholeAnswer`), and it must give up when the signal aborts, as `fetch` does. Prefer `fetchWithin`. */
export async function withTimeLimit<T>(ms: number, work: (signal: AbortSignal) => Promise<T>, outer?: AbortSignal | null): Promise<T> {
  const limit = startTimeLimit(ms, outer);
  try {
    return await work(limit.signal);
  } finally {
    limit.done();
  }
}

const NO_BODY = new Set([204, 205, 304]);

/**
 * The answer with its whole body already read, so a body that stalls after the headers is cut off by the same limit,
 * and nothing is left to read once the limit's timer is stopped. What it keeps: the status, the headers and the body's
 * bytes. What it drops: the headers that describe the bytes on the wire (`content-encoding`, `content-length`), since
 * the body arrives decoded; the reason phrase, which `new Response` refuses when it is not plain ASCII; and `url`,
 * `redirected` and `type`, which nothing here reads. The body can no longer be streamed.
 */
export async function wholeAnswer(response: Response): Promise<Response> {
  const body = NO_BODY.has(response.status) ? null : await response.arrayBuffer();
  const headers = new Headers(response.headers);
  headers.delete("content-encoding");
  headers.delete("content-length");
  return new Response(body, { status: response.status, headers });
}

/** `fetch`, given up after `ms`, with the whole answer read inside the limit and the timer stopped as soon as it is. */
export function fetchWithin(ms: number, input: string | URL, init: RequestInit = {}): Promise<Response> {
  return withTimeLimit(ms, async (signal) => wholeAnswer(await globalThis.fetch(input, { ...init, signal })), init.signal);
}

/** True when a request failed because its time limit ran out, not because the connection did. */
export const isTimeLimit = (error: unknown): boolean => error instanceof Error && error.name === TIME_LIMIT;
