// Zavisha prototype behind a password: Cloudflare Pages, advanced mode. Built by `proto.py publish`; do not edit.
// Every file of the prototype is inside this script and is sent only after the password was checked, so nothing of
// it exists as a static asset that could be served without this script.
const FILES = JSON.parse("__FILES__");
const MIN_PASSWORD = 12;

const HEADERS = {
  "X-Robots-Tag": "noindex, nofollow, noarchive",
  "Cache-Control": "no-store",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "Content-Security-Policy":
    "default-src 'self' 'unsafe-inline' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
};

function answer(status, body, extra = {}) {
  return new Response(body, { status, headers: { "Content-Type": "text/plain; charset=utf-8", ...HEADERS, ...extra } });
}

async function digest(text) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}

async function samePassword(given, expected) {
  const [a, b] = await Promise.all([digest(given), digest(expected)]);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

function decode(base64) {
  return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
}

function givenPassword(request) {
  const match = /^Basic ([A-Za-z0-9+/=]+)$/i.exec(request.headers.get("Authorization") || "");
  if (!match) return null;
  try {
    const pair = new TextDecoder().decode(decode(match[1]));
    const colon = pair.indexOf(":");
    return colon < 0 ? null : pair.slice(colon + 1); // any user name is accepted
  } catch {
    return null;
  }
}

export default {
  async fetch(request, env) {
    const expected = env.PROTOTYPE_PASSWORD;
    if (typeof expected !== "string" || expected.length < MIN_PASSWORD) {
      return answer(503, "The password of this page is not set.");
    }
    const given = givenPassword(request);
    if (given === null || !(await samePassword(given, expected))) {
      return answer(401, "Password required.", { "WWW-Authenticate": 'Basic realm="Prototype", charset="UTF-8"' });
    }
    if (request.method !== "GET" && request.method !== "HEAD") return answer(405, "Method not allowed.", { Allow: "GET, HEAD" });
    let path;
    try {
      path = decodeURIComponent(new URL(request.url).pathname).replace(/^\/+/, "");
    } catch {
      return answer(400, "Bad address.");
    }
    if (path === "" || path.endsWith("/")) path += "index.html";
    if (!Object.hasOwn(FILES, path)) return answer(404, "Not found.");
    const [type, body] = FILES[path];
    return answer(200, request.method === "HEAD" ? null : decode(body), { "Content-Type": type });
  },
};
