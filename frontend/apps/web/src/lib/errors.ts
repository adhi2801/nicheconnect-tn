import { isTimeLimit } from "@colyv/api";

// What went wrong with a call to the backend, in the terms a screen needs. The status and the stable `code` decide it, never the
// wording (docs/standards/backend.md section 3).
export type ErrorKind = "network" | "timeout" | "busy" | "rate_limited" | "unauthorized" | "forbidden" | "not_found" | "no_profile" | "unknown";

export class ApiError extends Error {
  readonly kind: ErrorKind;
  readonly status?: number;
  readonly code?: string;
  readonly requestId?: string;
  /** Seconds the backend asked us to wait. */
  readonly retryAfter?: number;

  constructor(kind: ErrorKind, status?: number, code?: string, requestId?: string, retryAfter?: number) {
    super(kind);
    this.kind = kind;
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
}

type Problem = { code?: string; request_id?: string | null } | undefined;

/** A call that never got an answer: too slow (its time limit ran out) or no connection at all. */
export const unansweredKind = (error: unknown): ErrorKind => (isTimeLimit(error) ? "timeout" : "network");

/** The words a screen shows for a failed read. Each says what happened and what to do (docs/standards/ux.md section 6). */
export function errorMessageKey(error: unknown): "common.offline" | "common.slow" | "common.busy" | "common.needsProfile" | "common.somethingWrong" {
  if (!(error instanceof ApiError)) return "common.somethingWrong";
  if (error.kind === "network") return "common.offline";
  if (error.kind === "timeout") return "common.slow";
  if (error.kind === "busy") return "common.busy";
  if (error.kind === "no_profile") return "common.needsProfile";
  return "common.somethingWrong";
}

export function kindFromStatus(status: number, code?: string): ErrorKind {
  if (status === 503 || code === "service_busy") return "busy";
  if (status === 504) return "timeout";
  if (status === 429) return "rate_limited";
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 404) return "not_found";
  // brand_profile_required, creator_profile_required (409): a new account that has not made its profile yet
  if (code?.endsWith("_profile_required")) return "no_profile";
  return "unknown";
}

export function apiErrorFrom(response: Response, body: unknown): ApiError {
  const problem = body as Problem;
  const retry = Number(response.headers.get("Retry-After"));
  return new ApiError(kindFromStatus(response.status, problem?.code), response.status, problem?.code, problem?.request_id ?? undefined, Number.isFinite(retry) && retry > 0 ? retry : undefined);
}

/** A 503 `service_busy` is "try again", never an error screen (docs/standards/frontend.md section 5): wait what the backend said,
 *  add a little jitter, repeat the same request, at most three times. A 429 is the person's own pace and is never retried. */
export const shouldRetry = (failures: number, error: unknown): boolean => error instanceof ApiError && error.kind === "busy" && failures < 3;
export const retryDelayMs = (error: unknown, random: () => number = Math.random): number => ((error instanceof ApiError && error.retryAfter) || 2) * 1000 + random() * 500;
