// Server-side helpers for the session routes under app/api/session. The browser never receives the refresh token:
// it lives in an httpOnly cookie that only these routes read (docs/standards/frontend.md section 10).
import { REFRESH_FIRST_TRY_MS, REFRESH_SECOND_TRY_MS, SERVER_TIME_LIMIT_MS, fetchWithin, isTimeLimit, type components } from "@colyv/api";
import { addressHeaders } from "./client-address.ts";

export type LoginTokens = components["schemas"]["LoginTokens"];

export const REFRESH_COOKIE = "colyv_rt";
// `||`, not `??`: a variable set but empty means "not set", never the relative URL "".
export const backendUrl = (): string => process.env.API_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/** Only the website's own pages may call these routes. SameSite=Strict on the cookie is the first defence; this is the second. */
export function isSameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  const host = request.headers.get("host");
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

/** One call to the backend: the URL it goes to and its headers, made while the browser's request is in hand. */
export type BackendCall = { url: string; headers: Headers };

/** A POST to the backend at `path`. The person's address goes along signed for the pathname actually fetched, so a prefix in
 *  API_URL is signed too, and the backend's per-address limits count the person, not this server (D-231,
 *  lib/server/client-address.ts). The browser's own X-Forwarded-For is never passed on: anyone can write it. */
export function backendCall(request: Request, path: string): BackendCall {
  const url = `${backendUrl()}${path}`;
  const signed = addressHeaders(request.headers, "POST", new URL(url).pathname);
  return { url, headers: new Headers({ "content-type": "application/json", accept: "application/json", ...signed }) };
}

export function refreshCookie(value: string, maxAge: number) {
  return { name: REFRESH_COOKIE, value, httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict" as const, path: "/api/session", maxAge };
}

const noStore = { "cache-control": "no-store" };

export const jsonResponse = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...noStore } });

export const problem = (status: number, code: string): Response =>
  new Response(JSON.stringify({ type: `about:blank`, title: code, status, code, request_id: null }), { status, headers: { "content-type": "application/problem+json", ...noStore } });

/** The backend could not be reached. Nothing was done, so the client treats it like "busy, try again". */
export const unavailable = (): Response => {
  const res = problem(503, "service_busy");
  res.headers.set("retry-after", "5");
  return res;
};

/**
 * Posts to the backend and reads its whole answer inside the time limit (SERVER_TIME_LIMIT_MS unless given), under the
 * browser's own limit, so this server still answers. A limit that runs out while the body is still arriving is caught
 * like one that runs out before the headers, and the limit's timer stops once the answer is read. Throws when no full
 * answer came in time: pass that to `unanswered`.
 */
export const askBackend = (call: BackendCall, body: unknown, ms: number = SERVER_TIME_LIMIT_MS): Promise<Response> =>
  fetchWithin(ms, call.url, { method: "POST", headers: call.headers, body: JSON.stringify(body), cache: "no-store" });

/**
 * Renews a sign-in, asking once more when no full answer came: the backend may have swapped the token and its answer been
 * lost, and it takes the old one once again within 30 seconds (D-264). Any answer at all, a refusal or "busy" included, is
 * the answer. A second silence is thrown: pass it to `unanswered`.
 */
export async function askToRenew(call: BackendCall, body: unknown, firstMs = REFRESH_FIRST_TRY_MS, secondMs = REFRESH_SECOND_TRY_MS): Promise<Response> {
  try {
    return await askBackend(call, body, firstMs);
  } catch {
    return askBackend(call, body, secondMs);
  }
}

/** The backend gave no answer. Too slow is a 504: it may have acted, so it is not retried as "busy"; unreachable is "busy". */
export const unanswered = (error: unknown): Response => (isTimeLimit(error) ? problem(504, "backend_timeout") : unavailable());

/** Hand a backend failure to the browser unchanged: its status, its problem body and its Retry-After. */
export async function relayFailure(upstream: Response): Promise<Response> {
  const headers = new Headers({ "content-type": upstream.headers.get("content-type") ?? "application/problem+json", ...noStore });
  const retry = upstream.headers.get("retry-after");
  if (retry) headers.set("retry-after", retry);
  return new Response(await upstream.text(), { status: upstream.status, headers });
}

/** What the browser may know about a login: everything except the refresh token. */
export const forBrowser = (t: LoginTokens) => ({ access_token: t.access_token, expires_in: t.expires_in, account: t.account });
