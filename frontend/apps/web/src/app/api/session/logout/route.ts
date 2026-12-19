import { cookies } from "next/headers";
import { after } from "next/server";
import { REFRESH_COOKIE, askBackend, backendCall, isSameOrigin, problem } from "@/lib/server/backend";

// Clears the cookie and answers at once, so a slow backend can never keep a signed-out person's cookie in the browser (a
// shared phone matters most). The backend is told afterwards, once the answer has gone; if it cannot be reached, the login
// ends when its token expires.
export async function POST(request: Request): Promise<Response> {
  if (!isSameOrigin(request)) return problem(403, "forbidden");
  const jar = await cookies();
  const token = jar.get(REFRESH_COOKIE)?.value;
  jar.delete({ name: REFRESH_COOKIE, path: "/api/session" });
  if (token) {
    // Made now, while the request is in hand; a fault in the setting never stops the cookie going and the 204.
    let call: ReturnType<typeof backendCall> | null = null;
    try {
      call = backendCall(request, "/api/v1/auth/logout");
    } catch {
      call = null;
    }
    const made = call;
    if (made) after(async () => {
      try {
        await askBackend(made, { refresh_token: token });
      } catch {
        // Unreachable or too slow: the cookie is already gone, and the token expires on its own.
      }
    });
  }
  return new Response(null, { status: 204, headers: { "cache-control": "no-store" } });
}
