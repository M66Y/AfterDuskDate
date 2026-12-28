// Cloudflare Worker: Private allowlisted RSS/JSON relay for RK3566 fetch-news.py
// Bind to a Custom Domain on your own zone (e.g., relay.afterdusk.date; do NOT use *.workers.dev in CN).
// Set Worker Secret: RELAY_TOKEN = <random strong token matching NEWS_RELAY_TOKEN in /etc/twilight/env>

const ALLOWED_HOSTS = new Set([
  "feeds.bbci.co.uk",
  "huggingface.co",
  "hf-mirror.com",
  "api.steampowered.com",
  "api.github.com",
  "openai.com",
  "hnrss.org",
  "feeds.reuters.com",
  "www.pubg.com",
  "pubg.com",
]);

function constantTimeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

export default {
  async fetch(request, env) {
    if (request.method !== "GET") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    const expected = (env.RELAY_TOKEN || "").trim();
    const provided = (request.headers.get("X-Relay-Token") || "").trim();
    if (!expected || !provided || !constantTimeEqual(provided, expected)) {
      return new Response("Unauthorized", { status: 401 });
    }

    const reqUrl = new URL(request.url);
    const targetRaw = reqUrl.searchParams.get("url") || "";
    let target;
    try {
      target = new URL(targetRaw);
    } catch {
      return new Response("Bad Request: invalid url", { status: 400 });
    }

    if (target.protocol !== "https:" || !ALLOWED_HOSTS.has(target.hostname.toLowerCase())) {
      return new Response("Forbidden host", { status: 403 });
    }

    const upstream = await fetch(target.toString(), {
      headers: {
        "User-Agent": "Mozilla/5.0 (compatible; AfterDuskNewsRelay/1.0)",
        Accept: request.headers.get("Accept") || "*/*",
      },
      cf: { cacheTtl: 300, cacheEverything: true },
    });

    const body = await upstream.arrayBuffer();
    const contentType = upstream.headers.get("content-type") || "application/octet-stream";
    return new Response(body, {
      status: upstream.status,
      headers: {
        "Content-Type": contentType,
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex",
      },
    });
  },
};
