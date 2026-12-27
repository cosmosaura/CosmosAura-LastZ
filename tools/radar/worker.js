// CØSMØS AURA Radar relay, for a free Cloudflare Worker.
// It keeps the Last Z Radar API key private: the key lives in the Worker secret
// RADAR_KEY and is never written in this file or sent to the web page.

const ORIGINS = ["https://cosmosaura.github.io"];
const UPSTREAM = "https://api.lastzradar.com";
const ALLOWED = /^\/v1\/(players\/[^/]+(\/[^/]+)?|alliances\/[^/]+(\/[^/]+)?)$/;
const KEEP_MS = 30 * 60 * 1000;      // repeat lookups reuse the answer for 30 minutes
const PER_VISITOR = 40;              // lookups one visitor can make...
const WINDOW_MS = 10 * 60 * 1000;    // ...in 10 minutes

// Both live in the Worker's memory: best effort, they empty when it restarts.
const cache = new Map();
const visits = new Map();

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const headers = {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": ORIGINS.includes(origin) ? origin : ORIGINS[0],
      "Vary": "Origin",
      "Cache-Control": "no-store",
    };
    const reply = (status, body) =>
      new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers });

    if (!ORIGINS.includes(origin)) return reply(403, { error: "origin", message: "Open this from the CosmosAura site." });
    if (request.method !== "GET") return reply(405, { error: "method", message: "Only GET works here." });
    const path = new URL(request.url).pathname;
    if (!ALLOWED.test(path)) return reply(404, { error: "path", message: "Unknown lookup." });
    if (!env.RADAR_KEY) return reply(500, { error: "no_key", message: "The RADAR_KEY secret is not set." });

    const now = Date.now();
    const hit = cache.get(path);
    if (hit && now - hit.at < KEEP_MS) return reply(hit.status, hit.body);

    const ip = request.headers.get("CF-Connecting-IP") || "?";
    let v = visits.get(ip);
    if (!v || now - v.from > WINDOW_MS) v = { from: now, n: 0 };
    v.n++;
    if (visits.size > 5000) visits.clear();
    visits.set(ip, v);
    if (v.n > PER_VISITOR) return reply(429, { error: "slow_down", message: "Too many lookups. Try again in a few minutes." });

    let res, body;
    try {
      res = await fetch(UPSTREAM + path, {
        headers: { "Authorization": "Bearer " + env.RADAR_KEY, "User-Agent": "CosmosAura-Radar/1.0", "Accept": "application/json" },
      });
      body = await res.text();
      JSON.parse(body);
    } catch (e) {
      return reply(502, { error: "upstream", message: "Last Z Radar did not answer. Try again shortly." });
    }
    if (res.status === 200 || res.status === 404 || res.status === 409) {
      if (cache.size > 300) cache.delete(cache.keys().next().value);
      cache.set(path, { at: now, status: res.status, body });
    }
    return reply(res.status, body);
  },
};
