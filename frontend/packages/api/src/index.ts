import createClient from "openapi-fetch";
import type { paths } from "./schema";
import { BROWSER_TIME_LIMIT_MS, wholeAnswer, withTimeLimit } from "./time-limit.ts";

export type { paths, components } from "./schema";
export { BROWSER_TIME_LIMIT_MS, REFRESH_BROWSER_TIME_LIMIT_MS, REFRESH_FIRST_TRY_MS, REFRESH_SECOND_TRY_MS, SERVER_TIME_LIMIT_MS, TIME_LIMIT, fetchWithin, isTimeLimit } from "./time-limit.ts";

export type ApiOptions = {
  /** How long a request may take, its answer's body included, before it fails as a time limit. */
  timeLimitMs?: number;
  /** The fetch to send with; tests give their own. */
  fetch?: (request: Request) => Promise<Response>;
};

/**
 * One typed client for the whole API. Types come from docs/api/openapi.json, never typed by hand.
 * `renewToken`, when given, is called once if a request is refused as signed-out; the request is then sent again with the new token.
 * Every request, the one sent again included, has its own time limit (time-limit.ts), its answer read whole inside it.
 */
export function createApi(baseUrl: string, getToken: () => string | null, renewToken?: () => Promise<string | null>, options: ApiOptions = {}) {
  const { timeLimitMs = BROWSER_TIME_LIMIT_MS, fetch: send = (request: Request) => globalThis.fetch(request) } = options;
  const timed = (request: Request): Promise<Response> =>
    withTimeLimit(timeLimitMs, async (signal) => wholeAnswer(await send(new Request(request, { signal }))), request.signal);
  const client = createClient<paths>({ baseUrl, fetch: timed });
  const originals = new WeakMap<Request, Request>();
  client.use({
    onRequest({ request }) {
      const token = getToken();
      if (token) request.headers.set("Authorization", `Bearer ${token}`);
      if (renewToken) originals.set(request, request.clone());
      return request;
    },
    async onResponse({ request, response }) {
      if (response.status !== 401 || !renewToken) return undefined;
      const original = originals.get(request);
      if (!original) return undefined;
      const token = await renewToken();
      if (!token) return undefined;
      original.headers.set("Authorization", `Bearer ${token}`);
      return timed(original);
    },
  });
  return client;
}
