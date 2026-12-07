// Fragrance Notes alerts: a Worker with no web address, only a schedule (every 5 minutes, wrangler.jsonc "crons").
//
// Until 2026-12-06 this Worker also served fragrancenotes.app (the site files, and the database pages fetched from the
// API server). The free plan stops a Worker after 100,000 requests a day, and bots crawling the site's addresses used
// that up twice (2026-12-05 and -06), taking the whole site down for the rest of the day. Now Cloudflare passes
// fragrancenotes.app straight to the server through the tunnel, like api.fragrancenotes.app; Cloudflare's normal
// proxy and cache have no daily request limit. What this Worker used to do there is now done by:
// - the site files: server/app.py static_get (from site/, copied to the server by worker/deploy.sh);
// - the visitor's country for the prices (?vc=): a Cloudflare Transform Rule, so the cache keeps one copy per country;
// - caching pages: a Cloudflare Cache Rule that follows the server's Cache-Control (bypassed for voters, fn_voter);
// - requests without a User-Agent, and /match or /compare addresses not opened from the site: firewall rules;
// - votes: they go to the server directly (it reads Cloudflare's CF-Connecting-IP for its in-memory limit).
// See PROJECT-CONTEXT.md (2026-12-06).
//
// scheduled() checks the server every few minutes and sends one email when it goes down and one when it is back
// (state in the KV namespace STATE; email through Cloudflare Email Routing, binding ALERT), plus the morning digest
// of the nightly maintenance and an email when the safety brake turns on.

import { EmailMessage } from "cloudflare:email";

const API = "https://api.fragrancenotes.app";
const FROM = "alerts@fragrancenotes.app";
// Workers send no User-Agent, and the zone blocks requests without one (firewall rule since 2026-12-06).
const UA = { "User-Agent": "fragrancenotes-worker" };

async function healthy() {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(`${API}/health`, { headers: UA, cf: { cacheTtl: 0 }, signal: AbortSignal.timeout(10000) });
      if (r.ok) return true;
    } catch (err) { /* try once more */ }
    await new Promise((resolve) => setTimeout(resolve, 20000));
  }
  return false;
}

async function mail(env, subject, text) {
  if (!env.ALERT || !env.ALERT_TO) return;
  const raw = [
    `From: Fragrance Notes alerts <${FROM}>`,
    `To: ${env.ALERT_TO}`,
    `Subject: ${subject}`,
    `Message-ID: <${crypto.randomUUID()}@fragrancenotes.app>`,
    `Date: ${new Date().toUTCString()}`,
    "MIME-Version: 1.0",
    "Content-Type: text/plain; charset=utf-8",
    "",
    text,
  ].join("\r\n");
  await env.ALERT.send(new EmailMessage(FROM, env.ALERT_TO, raw));
}

// Every morning (from 07:00 UTC): what last night's maintenance job fixed by itself and what it left for a person
// (GET /maintenance/week?days=1, see server/maintenance.py). Nothing to report: no email. The day that was sent is
// kept in STATE. (Daily for now while it settles; change DIGEST_DAYS to 7 and check getUTCDay() for weekly again.)
const DIGEST_DAYS = 1;
// The private review page (gate.py on the server): the key is filled in at deploy time from the server's
// data/review.key (worker/deploy.sh), so it is never in this public repo.
function reviewUrl(env) {
  return env.REVIEW_KEY && !env.REVIEW_KEY.startsWith("__")
    ? `${API}/review?key=${encodeURIComponent(env.REVIEW_KEY)}` : `${API}/review`;
}

// One email as soon as the safety brake turns on (nothing changes on the website until it is approved).
async function brakeAlert(env) {
  let st;
  try {
    const r = await fetch(`${API}/review/status`, { headers: UA, cf: { cacheTtl: 0 }, signal: AbortSignal.timeout(10000) });
    if (!r.ok) return;
    st = await r.json();
  } catch (err) { return; }
  const sent = await env.STATE.get("brakeSent");
  if (st.brake && sent !== st.brake) {
    await mail(env, "Fragrance Notes: safety brake is on",
      `The hourly rebuild was stopped before it reached the website: ${st.brake}.\n\n` +
      "The website keeps showing the last approved version of every page. Look at what changed and approve or " +
      `reject it here:\n${reviewUrl(env)}\n\nIf it looks like a mistake in the code, tell Claude.`);
    await env.STATE.put("brakeSent", st.brake);
  } else if (!st.brake && sent) {
    await env.STATE.delete("brakeSent");
  }
}

async function digest(env) {
  const now = new Date();
  if (now.getUTCHours() < 7) return;
  const today = now.toISOString().slice(0, 10);
  if ((await env.STATE.get("digestSent")) === today) return;
  let d;
  try {
    const r = await fetch(`${API}/maintenance/week?days=${DIGEST_DAYS}`, { headers: UA, signal: AbortSignal.timeout(15000) });
    if (!r.ok) return;
    d = await r.json();
  } catch (err) { return; }   // the server is down: the down-alert covers that; try again in 5 minutes
  const changes = d.changes || [], todo = d.todo || [], review = d.review || [];
  if (!changes.length && !todo.length && !review.length) { await env.STATE.put("digestSent", today); return; }
  const byKind = (list) => list.reduce((m, x) => ((m[x.kind] ||= []).push(x), m), {});
  const block = (list, empty) => {
    const groups = byKind(list);
    const kinds = Object.keys(groups);
    if (!kinds.length) return empty + "\n";
    return kinds.map((k) => `${k} (${groups[k].length}):\n` +
      groups[k].slice(0, 40).map((x) => `  - ${x.item}: ${x.detail}`).join("\n")).join("\n\n") + "\n";
  };
  let text = [
    `Fragrance Notes maintenance, night of ${d.since}`,
    "",
    "FIXED BY ITSELF (take a night back on the server with: python3 llm_review.py --undo YYYY-MM-DD)",
    block(changes, "Nothing."),
    `WAITING FOR YOUR OK (approve or reject: ${reviewUrl(env)})` + (d.brake ? `\nSAFETY BRAKE IS ON: ${d.brake}` : ""),
    block(review, "Nothing: everything on the website passed the checks."),
    "FOR YOU TO DECIDE (tell Claude which ones are right)",
    block(todo, "Nothing."),
  ];
  // Perfumes without a page where one visit with the extension helps most (server/missing.py). Only in an email that
  // is sent anyway: on their own they don't make one, or there would be an email every day.
  const missing = d.missing || [];
  if (missing.length) {
    text.push("MISSING NOTES, TOP " + missing.length + " (open with the extension and \"Help build the open perfume " +
      "database\" on; the full list: Missing notes on the review page)");
    for (const m of missing) {
      text.push(`  - ${m.item}: ${m.detail}`);
      for (const [label, url] of m.links || []) text.push(`      ${label}: ${url}`);
    }
    text.push("");
  }
  text = text.join("\n");
  await mail(env, `Fragrance Notes: ${review.length} waiting for your OK, ${changes.length} fixed, ${todo.length} to check`, text);
  await env.STATE.put("digestSent", today);
}

export default {
  // No address points here any more (no routes, no workers.dev): nothing should arrive.
  async fetch() {
    return new Response("Not found", { status: 404 });
  },

  async scheduled(event, env, ctx) {
    if (!env.STATE) return;
    ctx.waitUntil(digest(env));
    ctx.waitUntil(brakeAlert(env));
    const ok = await healthy();
    const downSince = await env.STATE.get("downSince");
    const now = new Date().toISOString();
    if (!ok && !downSince) {
      await env.STATE.put("downSince", now);
      await mail(env, "Fragrance Notes API is down",
        `api.fragrancenotes.app/health did not answer (checked twice, 20 s apart) at ${now}.\n\n` +
        "The extension panel can only show notes a shop page lists itself; lookups, prices and the " +
        "website (fragrancenotes.app comes from the same server) are unavailable.\n\n" +
        "Check the server (ubuntu-t): docker ps, docker logs fragrance-api, docker logs fragrance-cloudflared.");
    } else if (ok && downSince) {
      await env.STATE.delete("downSince");
      await mail(env, "Fragrance Notes API is back",
        `api.fragrancenotes.app answers again (${now}). It was down since ${downSince}.`);
    }
  },
};
