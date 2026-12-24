// The person's address, signed for the API (D-231, the outsider review's CO5).
//
// Sign-in, renewing a session and logging out reach the API from this server, not the browser, so the API would count every
// website user as this server's one address. The browser's own X-Forwarded-For cannot simply be passed on: it is whatever the
// browser wrote. So this server reads the person's address from its own edge, as the hosting says (CLIENT_IP_SOURCE), and
// sends it signed with a key only it and the API hold (CLIENT_IP_KEYS, the first signs). The API checks the signature in
// app/core/client_ip.py, which builds the same message; the shared test vector keeps the two in step.
//
// Next.js 16 sets X-Forwarded-For only when a request arrives without one (base-server.js, read 13 December 2026), so:
// - "edge-appended": behind a load balancer that appends the address it saw (AWS ALB's default "append" mode), the rightmost
//   entry is the person; every entry left of it is the browser's own claim and is never used;
// - "x-real-ip": a host that sets X-Real-IP itself and overwrites any the browser sent (Vercel; nginx with real_ip);
// - unset, or anything else: no edge to trust, so nothing is signed and the API counts this server, never a browser's claim.
import { createHmac } from "node:crypto";
import { BlockList, isIP } from "node:net";

export const SIGNED_ADDRESS = "x-colyv-client-ip";
export const SIGNATURE = "x-colyv-client-signature";

export type AddressSource = "edge-appended" | "x-real-ip" | "none";

export const addressSource = (raw: string | undefined): AddressSource =>
  raw === "edge-appended" || raw === "x-real-ip" ? raw : "none";

/** The person's address as this server's own edge saw it, or null when there is no edge to trust or no usable address. */
export function personAddress(headers: Headers, source: AddressSource): string | null {
  let candidate: string | undefined;
  if (source === "edge-appended") {
    candidate = (headers.get("x-forwarded-for") ?? "")
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean)
      .at(-1);
  } else if (source === "x-real-ip") {
    candidate = headers.get("x-real-ip")?.trim();
  }
  return candidate ? usable(candidate) : null;
}

// Never a person on the internet: private, loopback, link-local. Signing one would put everyone behind a fault on our own
// side (an edge that does not append) into one count; the API refuses them too (app/core/client_ip.py, _NOT_A_PERSON).
const NOT_A_PERSON = new BlockList();
for (const [network, prefix] of [["10.0.0.0", 8], ["172.16.0.0", 12], ["192.168.0.0", 16], ["100.64.0.0", 10], ["127.0.0.0", 8], ["169.254.0.0", 16], ["0.0.0.0", 8]] as const) {
  NOT_A_PERSON.addSubnet(network, prefix, "ipv4");
}
for (const [network, prefix] of [["::1", 128], ["::", 128], ["fc00::", 7], ["fe80::", 10]] as const) {
  NOT_A_PERSON.addSubnet(network, prefix, "ipv6");
}

/** One person, one spelling, as the API counts them: the zone dropped, IPv4 written as IPv6 made IPv4; null if not a person. */
export function usable(raw: string): string | null {
  let address = raw.split("%")[0] ?? "";
  const mapped = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/i.exec(address);
  if (mapped?.[1]) address = mapped[1];
  const family = isIP(address);
  if (family === 0) return null;
  return NOT_A_PERSON.check(address, family === 4 ? "ipv4" : "ipv6") ? null : address;
}

/** What is signed. Versioned, as the API's `signing_message` is, so a change of shape is never read as the old one. */
export const signingMessage = (timestamp: number, address: string, method: string, path: string): string =>
  `colyv-client-ip-v1\n${timestamp}\n${address}\n${method.toUpperCase()}\n${path}`;

/** The signature header's value: the time in whole seconds and the hex HMAC-SHA256. */
export const sign = (key: string, timestamp: number, address: string, method: string, path: string): string =>
  `t=${timestamp},s=${createHmac("sha256", key).update(signingMessage(timestamp, address, method, path)).digest("hex")}`;

type Env = Record<string, string | undefined>;

/** The API refuses a key under 32 characters (config.py, MIN_KEY_LENGTH); the website signs with none shorter. */
export const MIN_KEY_LENGTH = 32;

/** Why this server cannot sign at all, or null when it can. Only the setting is judged here, never a request. */
export function signingFault(env: Env): string | null {
  const raw = env.CLIENT_IP_SOURCE;
  if (addressSource(raw) === "none") return `CLIENT_IP_SOURCE is ${raw ? `"${raw}", not edge-appended or x-real-ip` : "unset"}`;
  const key = (env.CLIENT_IP_KEYS ?? "").split(",").map((part) => part.trim()).find(Boolean);
  if (!key) return "CLIENT_IP_KEYS is unset";
  if (key.length < MIN_KEY_LENGTH) return `CLIENT_IP_KEYS' first key is under ${MIN_KEY_LENGTH} characters`;
  return null;
}

let faultReported = false;

/** In production a server that cannot sign says so once, as an error: the API would count every website user as this one
 *  address (D-231 case a), and it raises no alarm when no header comes. The API itself refuses to start without its keys. */
export function reportSigningFault(env: Env, log: (message: string) => void = console.error): void {
  if (faultReported || env.NODE_ENV !== "production") return;
  const fault = signingFault(env);
  if (fault === null) return;
  faultReported = true;
  log(`client_ip.cannot_sign: ${fault}; the API will count every website user as one address (D-231)`);
}

/** For tests only: lets the once-only report fire again. */
export const resetSigningFaultForTests = (): void => {
  faultReported = false;
};

/** The two headers for one call to the API, or none when nothing can be signed. Never the browser's X-Forwarded-For. */
export function addressHeaders(
  incoming: Headers,
  method: string,
  path: string,
  env: Env = process.env,
  now: () => number = Date.now,
): Record<string, string> {
  reportSigningFault(env);
  if (signingFault(env) !== null) return {};
  // The first key that is not empty, as the API reads the list (config.py, client_ip_key_list).
  const key = (env.CLIENT_IP_KEYS ?? "").split(",").map((part) => part.trim()).find(Boolean) ?? "";
  const address = personAddress(incoming, addressSource(env.CLIENT_IP_SOURCE));
  if (!address) return {};
  return { [SIGNED_ADDRESS]: address, [SIGNATURE]: sign(key, Math.floor(now() / 1000), address, method, path) };
}
