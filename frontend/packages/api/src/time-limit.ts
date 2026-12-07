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
 * Renewing a sign-in is the exception. The backend swaps the refresh token as it answers, so giving up after it swapped
 * would lose the new token; the next renewal, sending the old one, would look like a stolen copy and end the login on
 * every device (app/modules/auth/service.py). So the website's server waits far longer for it, past anything the backend
 * takes while it is working, and the browser longer still, so the server's answer, carrying the new cookie, always
 * arrives. They are still limits: a backend that never answers ends in words, not a skeleton for ever.
 */
export const REFRESH_SERVER_TIME_LIMIT_MS = 30_000;
export const REFRESH_BROWSER_TIME_LIMIT_MS = 45_000;

/** The name a time limit's abort carries, so a caller can tell "too slow" from "no connection". */
export const TIME_LIMIT = "TimeoutError";

/**
 * A signal that aborts after `ms`, or as soon as `outer` aborts, whichever comes first. The timer is not cleared when the
 * answer's headers arrive, so reading the body is bounded too. Written without `AbortSignal.any`, which older phones lack.
 */
export function timeLimited(ms: number, outer?: AbortSignal | null): AbortSignal {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new DOMException(`No answer within ${ms} ms`, TIME_LIMIT)), ms);
  if (outer?.aborted) {
    clearTimeout(timer);
    controller.abort(outer.reason);
  } else {
    outer?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        controller.abort(outer.reason);
      },
      { once: true },
    );
  }
  return controller.signal;
}

/** True when a request failed because its time limit ran out, not because the connection did. */
export const isTimeLimit = (error: unknown): boolean => error instanceof Error && error.name === TIME_LIMIT;
