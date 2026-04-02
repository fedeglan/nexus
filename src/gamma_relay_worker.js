/**
 * Cloudflare Worker — Gamma API relay proxy.
 *
 * Relays GET requests to gamma-api.polymarket.com so the bot can discover
 * markets even when the origin IP is blocked.  Only whitelisted paths are
 * forwarded (/events and /markets/*).
 *
 * Deploy:
 *   npx wrangler deploy gamma_relay_worker.js --name gamma-relay
 *
 * Then set GAMMA_PROXY_HOST=https://gamma-relay.<your-account>.workers.dev
 * in your .env file.
 */

const UPSTREAM = "https://gamma-api.polymarket.com";

export default {
  async fetch(request) {
    const url = new URL(request.url);

    // Only allow GET
    if (request.method !== "GET") {
      return new Response("Method not allowed", { status: 405 });
    }

    // Whitelist: /events and /markets/{id}
    if (
      url.pathname !== "/events" &&
      !url.pathname.startsWith("/markets/") &&
      url.pathname !== "/markets"
    ) {
      return new Response("Not found", { status: 404 });
    }

    const upstream = UPSTREAM + url.pathname + url.search;

    try {
      const resp = await fetch(upstream, {
        method: "GET",
        headers: {
          "User-Agent": "polymarket-arb-bot/1.0",
          Accept: "application/json",
        },
      });

      return new Response(resp.body, {
        status: resp.status,
        headers: {
          "Content-Type": "application/json",
          "Access-Control-Allow-Origin": "*",
          "X-Upstream-Status": String(resp.status),
        },
      });
    } catch (err) {
      return new Response(
        JSON.stringify({ error: "Upstream unreachable", detail: err.message }),
        { status: 502, headers: { "Content-Type": "application/json" } }
      );
    }
  },
};
