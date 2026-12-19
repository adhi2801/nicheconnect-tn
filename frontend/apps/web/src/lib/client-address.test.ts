// The person's address, signed for the API (D-231). The shared test vector is the API's own (tests/core/test_client_ip_signed.py),
// so a change on either side that the other does not make fails here or there.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { SIGNATURE, SIGNED_ADDRESS, addressHeaders, addressSource, personAddress, reportSigningFault, resetSigningFaultForTests, sign, signingFault, usable } from "./server/client-address.ts";

const KEY = "a".repeat(40);
const NOW_MS = 1_765_600_000_000;
const PATH = "/api/v1/auth/otp/verify";
const VECTOR = "t=1765600000,s=22eea61db75823904114008c52b61e93c7d1b67c121f2808a600840f6110af43";

const env = (source: string | undefined, keys: string | undefined = `${KEY},${"b".repeat(40)}`) => ({ CLIENT_IP_SOURCE: source, CLIENT_IP_KEYS: keys });
const headers = (values: Record<string, string>) => new Headers(values);

test("the website signs exactly as the API checks: the shared test vector", () => {
  assert.equal(sign(KEY, 1_765_600_000, "203.0.113.9", "POST", PATH), VECTOR);
});

test("behind a load balancer that appends, the rightmost address is the person and the browser's own claims are never used", () => {
  const incoming = headers({ "x-forwarded-for": "198.51.100.66, 192.0.2.1, 203.0.113.9" });

  assert.equal(personAddress(incoming, "edge-appended"), "203.0.113.9");
  assert.deepEqual(addressHeaders(incoming, "POST", PATH, env("edge-appended"), () => NOW_MS), {
    [SIGNED_ADDRESS]: "203.0.113.9",
    [SIGNATURE]: VECTOR,
  });
});

test("a host that sets X-Real-IP itself is read from that header, never from X-Forwarded-For", () => {
  const incoming = headers({ "x-real-ip": "203.0.113.9", "x-forwarded-for": "198.51.100.66" });

  assert.equal(personAddress(incoming, "x-real-ip"), "203.0.113.9");
});

test("with no edge named, nothing is signed, whatever the browser wrote", () => {
  const incoming = headers({ "x-forwarded-for": "203.0.113.9", "x-real-ip": "203.0.113.9" });

  for (const source of [undefined, "", "socket", "X-REAL-IP"]) {
    assert.equal(addressSource(source), "none");
    assert.deepEqual(addressHeaders(incoming, "POST", PATH, env(source)), {}, String(source));
  }
});

test("without a key nothing is signed", () => {
  const incoming = headers({ "x-forwarded-for": "203.0.113.9" });

  for (const keys of [undefined, "", " ,"]) {
    assert.deepEqual(addressHeaders(incoming, "POST", PATH, { CLIENT_IP_SOURCE: "edge-appended", CLIENT_IP_KEYS: keys }), {}, String(keys));
  }
});

test("anything but an address at the edge's place signs nothing", () => {
  for (const value of ["", "unknown", "203.0.113.9:443", "203.0.113.9, ", "not an address"]) {
    const incoming = headers({ "x-forwarded-for": value, "x-real-ip": value });
    assert.equal(personAddress(incoming, "edge-appended"), value === "203.0.113.9, " ? "203.0.113.9" : null, value);
    assert.equal(personAddress(incoming, "x-real-ip"), null, value);
  }
});

test("the first key signs, and the time is whole seconds", () => {
  const signed = addressHeaders(headers({ "x-forwarded-for": "203.0.113.9" }), "POST", PATH, env("edge-appended"), () => NOW_MS + 999);

  assert.equal(signed[SIGNATURE], VECTOR);
});

/** Runs `body` with these environment variables set, then puts them back. */
async function withEnv(values: Record<string, string>, body: () => Promise<void> | void) {
  const before = Object.fromEntries(Object.keys(values).map((name) => [name, process.env[name]]));
  Object.assign(process.env, values);
  try {
    await body();
  } finally {
    for (const [name, value] of Object.entries(before)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  }
}

const browserRequest = () =>
  new Request("http://localhost/api/session/verify", { method: "POST", headers: { "x-forwarded-for": "198.51.100.66, 203.0.113.9", "x-real-ip": "198.51.100.66" } });

test("the headers sent to the backend carry the signed address and never the browser's X-Forwarded-For", async () => {
  const { backendCall } = await import("./server/backend.ts");
  await withEnv({ CLIENT_IP_SOURCE: "edge-appended", CLIENT_IP_KEYS: KEY, API_URL: "http://api.internal:8000" }, () => {
    const { url, headers: sent } = backendCall(browserRequest(), PATH);

    assert.equal(url, `http://api.internal:8000${PATH}`);
    assert.equal(sent.get("x-forwarded-for"), null);
    assert.equal(sent.get("x-real-ip"), null);
    assert.equal(sent.get(SIGNED_ADDRESS), "203.0.113.9");
    assert.match(sent.get(SIGNATURE) ?? "", /^t=\d+,s=[0-9a-f]{64}$/);
    assert.deepEqual([...sent.keys()].sort(), ["accept", "content-type", SIGNED_ADDRESS, SIGNATURE].sort());
  });
});

test("an API_URL with a path prefix is signed for the pathname the API receives, not the bare path", async () => {
  const { backendCall } = await import("./server/backend.ts");
  await withEnv({ CLIENT_IP_SOURCE: "edge-appended", CLIENT_IP_KEYS: KEY, API_URL: "http://gateway.internal/colyv" }, () => {
    const { url, headers: sent } = backendCall(browserRequest(), PATH);
    const timestamp = Number(/^t=(\d+),/.exec(sent.get(SIGNATURE) ?? "")?.[1]);

    assert.equal(url, `http://gateway.internal/colyv${PATH}`);
    assert.equal(sent.get(SIGNATURE), sign(KEY, timestamp, "203.0.113.9", "POST", `/colyv${PATH}`));
  });
});

test("each session route names its backend path once, through backendCall, and never touches X-Forwarded-For", () => {
  const routes = join(import.meta.dirname, "..", "app", "api", "session");
  for (const route of readdirSync(routes)) {
    const source = readFileSync(join(routes, route, "route.ts"), "utf8");
    const paths = [...source.matchAll(/"\/api\/v1\/[^"]+"/g)];
    assert.equal(paths.length, 1, `${route} writes its backend path once`);
    assert.match(source, /backendCall\(\s*request,\s*"\/api\/v1\//, `${route} signs through backendCall`);
    assert.doesNotMatch(source, /x-forwarded-for/i, route);
  }
});

test("one person, one spelling, as the API counts them: the zone dropped, IPv4 written as IPv6 made IPv4", () => {
  assert.equal(usable("::ffff:203.0.113.9"), "203.0.113.9");
  assert.equal(usable("2001:db8::1%eth0"), "2001:db8::1");
  assert.equal(usable("203.0.113.9"), "203.0.113.9");
});

test("a private, loopback or link-local address is never signed: it is not a person on the internet", () => {
  for (const address of ["10.1.2.3", "172.16.0.9", "192.168.1.1", "100.64.0.1", "127.0.0.1", "169.254.1.1", "::1", "fd00::1", "fe80::1%eth0", "::ffff:10.1.2.3"]) {
    assert.equal(usable(address), null, address);
    const incoming = headers({ "x-forwarded-for": `203.0.113.9, ${address}` });
    assert.deepEqual(addressHeaders(incoming, "POST", PATH, env("edge-appended"), () => NOW_MS), {}, address);
  }
});

test("the signing key is the first that is not empty, as the API reads the list", () => {
  const incoming = headers({ "x-real-ip": "203.0.113.9" });

  assert.deepEqual(addressHeaders(incoming, "POST", PATH, env("x-real-ip", ` ,${KEY}`), () => NOW_MS), {
    [SIGNED_ADDRESS]: "203.0.113.9",
    [SIGNATURE]: VECTOR,
  });
});

test("a setting that cannot sign is named: unknown or unset edge, no key, a key shorter than the API accepts", () => {
  assert.equal(signingFault({ CLIENT_IP_SOURCE: "edge-appended", CLIENT_IP_KEYS: KEY }), null);
  assert.match(signingFault({ CLIENT_IP_SOURCE: "edge_appended", CLIENT_IP_KEYS: KEY }) ?? "", /edge_appended/);
  assert.match(signingFault({ CLIENT_IP_KEYS: KEY }) ?? "", /unset/);
  assert.match(signingFault({ CLIENT_IP_SOURCE: "x-real-ip" }) ?? "", /CLIENT_IP_KEYS is unset/);
  assert.match(signingFault({ CLIENT_IP_SOURCE: "x-real-ip", CLIENT_IP_KEYS: "k".repeat(31) }) ?? "", /under 32/);
});

test("a key the API would refuse is never used to sign", () => {
  const incoming = headers({ "x-real-ip": "203.0.113.9" });

  assert.deepEqual(addressHeaders(incoming, "POST", PATH, env("x-real-ip", "k".repeat(31)), () => NOW_MS), {});
});

test("in production a server that cannot sign says so once, as an error; elsewhere it stays quiet", () => {
  const logged: string[] = [];
  const log = (message: string) => logged.push(message);
  resetSigningFaultForTests();
  reportSigningFault({ NODE_ENV: "development" }, log);
  reportSigningFault({ NODE_ENV: "production", CLIENT_IP_SOURCE: "edge-appended", CLIENT_IP_KEYS: KEY }, log);
  assert.deepEqual(logged, []);

  reportSigningFault({ NODE_ENV: "production", CLIENT_IP_KEYS: KEY }, log);
  reportSigningFault({ NODE_ENV: "production", CLIENT_IP_KEYS: KEY }, log);

  assert.equal(logged.length, 1);
  assert.match(logged[0] ?? "", /^client_ip\.cannot_sign: CLIENT_IP_SOURCE is unset/);
  resetSigningFaultForTests();
});

test("a real call through addressHeaders reports the fault, so a misconfigured production server is never silent", () => {
  const logged: string[] = [];
  const original = console.error;
  console.error = (message: string) => void logged.push(message);
  resetSigningFaultForTests();
  try {
    const sent = addressHeaders(headers({ "x-real-ip": "203.0.113.9" }), "POST", PATH, { NODE_ENV: "production", CLIENT_IP_SOURCE: "x-real-ip" });

    assert.deepEqual(sent, {});
    assert.equal(logged.length, 1);
    assert.match(logged[0] ?? "", /client_ip\.cannot_sign: CLIENT_IP_KEYS is unset/);
  } finally {
    console.error = original;
    resetSigningFaultForTests();
  }
});

test("an API_URL set but empty falls back, so building a call never throws on a relative URL", async () => {
  const { backendCall } = await import("./server/backend.ts");
  await withEnv({ API_URL: "", NEXT_PUBLIC_API_URL: "" }, () => {
    assert.equal(backendCall(browserRequest(), PATH).url, `http://localhost:8000${PATH}`);
  });
});
