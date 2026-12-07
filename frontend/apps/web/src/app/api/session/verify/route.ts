import { cookies } from "next/headers";
import { askBackend, backendHeaders, forBrowser, isSameOrigin, jsonResponse, problem, refreshCookie, relayFailure, unanswered, type LoginTokens } from "@/lib/server/backend";

// Checks the login code with the backend, keeps the refresh token in an httpOnly cookie, and gives the browser only the access token.
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return problem(403, "forbidden");
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return problem(400, "bad_request");
  }
  let upstream: Response;
  try {
    upstream = await askBackend("/api/v1/auth/otp/verify", backendHeaders(request), body);
  } catch (error) {
    return unanswered(error);
  }
  if (!upstream.ok) return relayFailure(upstream);
  const tokens = (await upstream.json()) as LoginTokens;
  (await cookies()).set(refreshCookie(tokens.refresh_token, tokens.refresh_expires_in));
  return jsonResponse(forBrowser(tokens));
}
