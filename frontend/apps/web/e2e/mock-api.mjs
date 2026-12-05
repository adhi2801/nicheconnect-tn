// A stand-in for the backend's login endpoints, written to docs/api/openapi.json. It is NOT the real backend: it exists so the
// browser tests run anywhere. It refuses a refresh token used twice and ends every login, as the real one does (POST /auth/refresh).
import { createServer } from "node:http";

const port = Number(process.env.PORT ?? 8098);
const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*", "Access-Control-Allow-Methods": "POST, GET, PUT, PATCH, DELETE, OPTIONS", "Access-Control-Expose-Headers": "Retry-After, X-Request-ID, WWW-Authenticate" };

let n, valid, used, reuseDetected, refreshCalls, lastForwardedFor, refreshDelayMs, tokens, scenario, calls, writes, created, lastQuery, sentApps, withdrawn, reports, blocked;
/** A test's chosen delay, as a whole number of milliseconds between 0 and 10 seconds: a scenario can slow a reply, never hang the
 *  stand-in (CodeQL js/resource-exhaustion, alerts 16 and 17). */
const pause = (ms) => new Promise((done) => setTimeout(done, Math.min(Math.max(Math.trunc(Number(ms)) || 0, 0), 10_000)));
const defaults = () => ({ attention: "items", profile: "found", totals: "money", unread: 3, busyOnce: false, deals: "full", names: true, createProfile: "ok", discover: "items", apply: "ok", applications: "some", campaigns: "some", reports: "some", evidence: "ok", extraStages: false, withdraw: "ok", applicationsDelayMs: 0, campaignDelayMs: 0 });
const reset = () => { n = 0; valid = new Map(); used = new Set(); tokens = new Map(); reuseDetected = false; refreshCalls = 0; lastForwardedFor = null; refreshDelayMs = 0; scenario = defaults(); calls = {}; writes = []; created = false; lastQuery = null; sentApps = []; withdrawn = new Set(); reports = new Map(); blocked = new Set(); };

// ---- The creator's journey: campaigns, applications (contract: CampaignRead, ApplicationRead, BrandReliabilityRead) ----
const CAMPAIGN_TITLES = ["Diwali sweets reel", "Filter coffee tasting", "Silk saree styling", "Millet snacks launch", "Temple town food walk"];
const campaign = (i, extra = {}) => ({
  id: `c-${i}`, brand_id: i % 2 ? "b-new" : "b-good", brand_name: i % 2 ? "Kovai Organics" : "Chennai Bakes", brand_name_flag: null,
  title: `${CAMPAIGN_TITLES[i % 5]} ${i}`, description: "Looking for Tamil Nadu creators to feature our products. Content in Tamil is welcome.",
  deliverables: "2 reels", deliverable_items: [{ format: "reel", platform: "instagram", quantity: 2, note: null }],
  campaign_type: i % 7 === 3 ? "barter" : "paid", budget_min_paise: i % 7 === 3 ? null : 500_000, budget_max_paise: i % 7 === 3 ? null : 1_500_000,
  cities: ["Madurai", "Chennai"], niches: i % 3 ? ["food"] : ["fashion", "lifestyle"], applications_close_on: "2026-12-15", applications_close_at: "2026-12-15T18:30:00Z",
  applications_open: true, status: "open", applicant_count: null, verified_domain: i % 2 ? null : { domain: "chennaibakes.in", dnssec_validated: false, last_checked_at: "2026-11-20T00:00:00Z", registered_on: "2019-03-02", verified_since: "2026-10-01T00:00:00Z" },
  text_flags: [], created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", currency: "INR", ...extra,
});
const ALL_CAMPAIGNS = Array.from({ length: 25 }, (_, i) => campaign(i + 1));
const SPECIAL = {
  "c-flagged": campaign(90, { id: "c-flagged", description: "Pay a ₹500 registration fee to apply.", text_flags: [{ field: "description", flag: "asks_for_money" }] }),
  "c-closed": campaign(91, { id: "c-closed", applications_open: false }),
  // A website registered ten days before today: the screen must say so plainly.
  "c-newdomain": campaign(92, { id: "c-newdomain", verified_domain: { domain: "chennaibakes-offers.in", dnssec_validated: false, last_checked_at: "2026-11-20T00:00:00Z", registered_on: new Date(Date.now() - 10 * 86_400_000).toISOString().slice(0, 10), verified_since: "2026-11-20T00:00:00Z" } }),
};
const application = (id, campaignId, status, changed, extra = {}) => ({
  id, campaign_id: campaignId, creator_id: "cr-1", status, status_changed_at: changed, created_at: changed, updated_at: changed, pitch: "I make Madurai food reels every week.",
  quoted_amount_paise: 600_000, agreed_amount_paise: null, currency: "INR", rejection_reason: null, rejection_note: null, decline_reason: null, first_answered_at: null,
  invitation_note: null, open_offer: null, origin: "applied", repeat_of_application_id: null, text_flags: [], ...extra,
});
const myApplications = () => {
  if (scenario.applications === "empty") return [...sentApps];
  const base = [
    application("a-1", "c-2", "submitted", "2026-11-20T05:00:00Z"),
    application("a-2", "c-4", "shortlisted", "2026-11-22T05:00:00Z"),
    application("a-3", "c-6", "rejected", "2026-11-18T19:00:00Z", { rejection_reason: "budget_mismatch", rejection_note: "Call me on 98765 43210 to discuss.", text_flags: [{ field: "rejection_note", flag: "phone_number" }] }),
    application("a-4", "c-gone", "withdrawn", "2026-11-10T05:00:00Z"),
    application("a-5", "c-8", "invited", "2026-11-21T05:00:00Z", { origin: "invited", invitation_note: "Loved your Madurai reels. Join our launch?" }),
    application("a-6", "c-1", "withdrawn", "2026-11-09T05:00:00Z"), // the one from another brand (Kovai Organics)
  ];
  return [...sentApps, ...base].map((a) => (withdrawn.has(a.id) ? { ...a, status: "withdrawn" } : a));
};

// ---- The brand's dashboard: its campaigns and each one's report (contract: CampaignRead, CampaignReportRead). Dates are relative to today. ----
const ahead = (days) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
const BRAND_CAMPAIGNS = [
  campaign(1, { id: "c-1", brand_id: "br-1", brand_name: "Chennai Bakes", title: "Diwali sweets reel", status: "open", updated_at: "2026-11-24T00:00:00Z" }),
  campaign(2, { id: "c-2", brand_id: "br-1", brand_name: "Chennai Bakes", title: "Filter coffee tasting", status: "open", updated_at: "2026-11-20T00:00:00Z" }),
  campaign(3, { id: "c-3", brand_id: "br-1", brand_name: "Chennai Bakes", title: "Silk saree styling", status: "closed", applications_open: false, updated_at: "2026-11-10T00:00:00Z" }),
  campaign(4, { id: "c-4", brand_id: "br-1", brand_name: "Chennai Bakes", title: "Millet snacks launch", status: "draft", updated_at: "2026-11-26T00:00:00Z" }),
];
const nums = (o = {}) => ({ views: null, reach: null, impressions: null, likes: null, comments: null, saves: null, shares: null, ...o });
// Every field ReportDealRead requires (docs/api/openapi.json), so the screens meet the real shape, not a convenient subset. The source
// is the contract's own constant.
const reportDeal = (id, stage, name, handle, results) => ({
  deal_memo_id: id, stage, creator: { display_name: name, handle }, content_url: null, currency: "INR", deliverables: "2 reels",
  waiting_on: null, has_open_dispute: false, accepted_on: "2026-11-02", approved_on: null, approved_by_clock: false, first_submitted_on: null,
  content_due_on: null, work_due_on: null, delivered_on_time: null, disclosure_confirmed: null, fee_amount_paise: null,
  payment_state: null, payment_due_on: null, payment_marked_paid_on: null, payment_confirmed_on: null, paid_on_time: null,
  record: { entries: 3, intact: true, latest_seal: null, stamped_on: null },
  results: { numbers: nums(), readings: 0, readings_marked_wrong: 0, includes_abbreviated: false, source: "read_from_screenshots", ...results },
});
// The totals fields the screens do not read yet, present so the shape is whole.
const totalsRest = { currency: "INR", barter_deals_agreed: 0, deliveries_judged: 0, delivered_on_time: 0, payments_sent: 0, payments_sent_on_time: 0, records_intact: true,
  results: { numbers: nums(), readings: 0, readings_marked_wrong: 0, includes_abbreviated: false, source: "read_from_screenshots" } };
const counts = (o) => ({ submitted: 0, shortlisted: 0, accepted: 0, rejected: 0, withdrawn: 0, invited: 0, declined: 0, ...o });
const reportDealFull = (id, stage, name, handle, o = {}) => ({ ...reportDeal(id, stage, name, handle, o.results ?? {}), fee_amount_paise: o.fee ?? 600_000, work_due_on: o.due ?? null, content_due_on: o.due ?? null, payment_state: o.pay ?? null });
const money = (agreed, marked, confirmed) => ({ ...totalsRest, agreed_value_paise: agreed, marked_paid_paise: marked, confirmed_paise: confirmed });
const REPORTS = {
  "c-1": { title: "Diwali sweets reel", totals: { applications: counts({ submitted: 3, shortlisted: 2, accepted: 5, rejected: 1 }), deals: 7, deals_agreed: 7, deals_finished: 3, ...money(4_200_000, 2_700_000, 1_800_000) }, deals: [
    reportDealFull("m-3", "payment", "Priya Eats", "priya", { fee: 700_000, pay: "paid", results: { numbers: nums({ views: 48_200, reach: 36_000, likes: 3_100, comments: 212, saves: 540 }), readings: 2, includes_abbreviated: true } }),
    reportDealFull("m-6", "finished", "Arun Tastes", "arun", { fee: 800_000, pay: "confirmed", results: { numbers: nums({ views: 12_500, reach: 9_800, likes: 900, comments: 41 }), readings: 1 } }),
    reportDealFull("m-12", "finished", "Meera Makes", "meera", { fee: 650_000, pay: "confirmed", results: { numbers: nums({ views: 31_400, reach: 24_100, likes: 2_200, comments: 140, saves: 310 }), readings: 1 } }),
    reportDealFull("m-13", "payment", "Divya Daily", "divya", { fee: 500_000, pay: "unconfirmed", results: { numbers: nums({ views: 9_800, reach: 7_500, likes: 700, comments: 33 }), readings: 1 } }),
    reportDealFull("m-16", "finished", "Nisha Nibbles", "nisha", { fee: 550_000, pay: "confirmed", results: { numbers: nums({ views: 21_000, reach: 15_000, likes: 1_600, comments: 88 }), readings: 2 } }),
    reportDealFull("m-11", "in_progress", "Suresh Snaps", "suresh", { fee: 650_000, due: ahead(5) }),
    reportDealFull("m-14", "in_progress", "Anand Cuts", "anand", { fee: 350_000, due: ahead(9) }),
  ] },
  "c-2": { title: "Filter coffee tasting", totals: { applications: counts({ submitted: 1, accepted: 1 }), deals: 1, deals_agreed: 1, deals_finished: 0, ...money(500_000, 0, 0) }, deals: [
    reportDealFull("m-5", "agreed", "Divya Daily", "divya", { fee: 500_000, due: ahead(15) }),
  ] },
  "c-3": { title: "Silk saree styling", totals: { applications: counts({ shortlisted: 1, accepted: 1, rejected: 2 }), deals: 1, deals_agreed: 1, deals_finished: 1, ...money(300_000, 300_000, 300_000) }, deals: [
    reportDealFull("m-8", "finished", "Kavya Plates", "kavya", { fee: 300_000, pay: "confirmed", results: { numbers: nums({ reach: 7_400, likes: 380 }), readings: 1, readings_marked_wrong: 1 } }),
  ] },
};
// The deals the sample has, as the memo list answers them (the same rows serve one deal's page).
function memosFor(role) {
  // [id, stage, waiting_on, fee, content_due_on, brand name, creator name, campaign, dispute]
  const rows = [
    ["m-1", "payment", "creator", 700_000, "2026-10-14", "Chennai Bakes", "Lakshmi Loves", "Diwali sweets reel", false],
    ["m-2", "in_progress", "creator", 650_000, "2026-10-25", "Madurai Masala Co.", "Lakshmi Loves", "Spice box unboxing", false],
    ["m-3", "in_progress", "brand", 550_000, "2026-10-30", "Tanjore Coffee", "Priya Eats", "Filter coffee tasting", false],
    ["m-4", "memo_sent", "creator", 500_000, "2026-11-06", "Kovai Organics", "Karthik Bites", "Millet snacks launch", false],
    ["m-5", "agreed", "creator", 420_000, "2026-11-12", "Karur Kitchenware", "Divya Daily", "Kolu set styling", false],
    ["m-6", "finished", null, 800_000, "2026-10-02", "Anbu Sweets", "Arun Tastes", "Mithai box reel", false],
    ["m-7", "declined", null, 300_000, null, "Salem Spice House", "Rohit Reels", "Chilli powder shoot", false],
    ["m-8", "cancelled", null, 300_000, null, "Erode Textiles", "Kavya Plates", "Saree styling", false],
    ["m-11", "payment", "brand", 650_000, "2026-10-20", "Trichy Tiffins", "Suresh Snaps", "Combo meal reels", true],
  ];
  if (role === "brand") rows.push(["m-9", "draft", "brand", null, null, "Chennai Bakes", "Anand Cuts", "Protein laddu launch", false]);
  if (scenario.extraStages) rows.push(["m-20", "draft_review", "brand", 450_000, "2026-12-01", "Chennai Bakes", "Rahul Reels", "Diwali sweets reel", false]);
  const WORK_DUE = { "m-2": ahead(2), "m-3": ahead(6), "m-4": ahead(9), "m-5": ahead(15) };
  const items = rows.map(([id, stage, waiting, fee, due, brandName, creatorName, title, dispute]) => ({
    work_due_on: WORK_DUE[id] ?? null,
    id, application_id: "a-" + id, stage, status: stage === "draft" ? "draft" : stage === "declined" ? "declined" : stage === "cancelled" ? "cancelled" : stage === "memo_sent" ? "sent" : "accepted",
    waiting_on: waiting, fee_amount_paise: fee, agreed_amount_paise: stage === "memo_sent" || stage === "draft" ? null : fee, content_due_on: due, updated_at: "2026-10-2" + (id.length % 9) + "T10:00:00Z", has_open_dispute: dispute, currency: "INR",
    ...(scenario.names ? { campaign_title: title, counterparty_name: role === "creator" ? brandName : creatorName } : {}),
  }));
  return items;
}

// The payments the sample has (the same list serves one deal's payment).
function paymentsList() {
  const pay = (id, memo, amount, state, due, days, brandName, creatorName, handle, title) => ({ id, deal_memo_id: memo, amount_paise: amount, state, due_on: due, days_overdue: days, brand_name: brandName, creator_display_name: creatorName, creator_handle: handle, campaign_title: title, campaign_id: "c-1", brand_id: "b-1", creator_id: "cr-9", currency: "INR", has_open_dispute: false, created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z", marked_paid_at: null, confirmed_at: null, method: null, reference: null, reference_auto_matchable: false });
  return [
    pay("p-1", "m-1", 700_000, "paid", ahead(-1), 0, "Chennai Bakes", "Lakshmi Loves", "lakshmi", "Diwali sweets reel"),
    pay("p-2", "m-11", 650_000, "late", ahead(-3), 3, "Trichy Tiffins", "Suresh Snaps", "suresh", "Combo meal reels"),
    pay("p-3", "m-6", 800_000, "confirmed", "2026-10-09", 0, "Anbu Sweets", "Arun Tastes", "arun", "Mithai box reel"),
    pay("p-4", "m-20", 450_000, "due", "2026-11-05", 0, "Kovai Organics", "Karthik Bites", "karthik", "Millet snacks launch"),
  ];
}

reset();

const send = (res, status, body, extra = {}) => { res.writeHead(status, { ...cors, "Content-Type": status >= 400 ? "application/problem+json" : "application/json", ...extra }); res.end(body === undefined ? undefined : JSON.stringify(body)); };
const fail = (res, status, code, extra) => send(res, status, { type: "https://example.test/errors/" + code, title: code, status, code, detail: null, errors: null, request_id: "01MOCKREQUEST" }, extra);
const grant = (role, isNew) => {
  n += 1;
  const refresh = `mock-refresh-${n}-${Math.random().toString(36).slice(2)}-0123456789`;
  valid.set(refresh, role);
  tokens.set(`mock-access-${n}`, role);
  return { access_token: `mock-access-${n}`, refresh_token: refresh, token_type: "bearer", expires_in: 900, refresh_expires_in: 2592000, account: { id: `acc-${role}`, role, is_new: isNew } };
};

createServer((req, res) => {
  if (req.method === "OPTIONS") { res.writeHead(204, cors); return res.end(); }
  let raw = "";
  req.on("data", (c) => (raw += c));
  req.on("end", async () => {
    const body = raw ? JSON.parse(raw) : {};
    if (req.url === "/__state") return send(res, 200, { reuseDetected, refreshCalls, lastForwardedFor, liveLogins: valid.size, calls, writes, lastQuery });
    if (req.url === "/__scenario") { scenario = { ...defaults(), ...body }; return send(res, 200, scenario); }
    if (req.url === "/__reset") { reset(); return send(res, 200, {}); }
    if (req.url === "/__calls/reset") { calls = {}; return send(res, 200, {}); } // count one screen's calls, not the screens before it
    if (req.url === "/__slow-refresh") { refreshDelayMs = Number(body.ms ?? 0); return send(res, 200, {}); }

    // ---- Today's data. Each answers only to a token this mock issued, as the real ones do. ----
    const role = tokens.get((req.headers.authorization ?? "").replace("Bearer ", ""));
    const path = req.url.split("?")[0];
    if (path.startsWith("/api/v1/") && !path.startsWith("/api/v1/auth/")) {
      calls[path] = (calls[path] ?? 0) + 1;
      if (!role) return fail(res, 401, "not_authenticated");
      const query = new URL(req.url, "http://mock").searchParams;
      const key = req.headers["idempotency-key"] ?? null;
      const record = (what) => writes.push({ what, key, body });

      if (path === "/api/v1/creators/me" && req.method === "POST") {
        record("create-profile");
        const mode = scenario.createProfile;
        if (mode === "busyOnce" && writes.filter((w) => w.what === "create-profile").length === 1) return fail(res, 503, "service_busy", { "Retry-After": "1" });
        if (mode === "handle_taken") return fail(res, 409, "handle_taken");
        if (mode === "underage") return fail(res, 422, "must_be_18_or_over");
        if (mode === "rate") return fail(res, 429, "rate_limited", { "Retry-After": "40" });
        created = true;
        return send(res, 201, { id: "cr-1", account_id: "acc-creator", display_name: body.display_name, handle: body.handle, city: body.city, niches: body.niches, languages: body.languages, bio: null, passport_published_at: null, rate_card_public_at: null, created_at: "2026-11-26T00:00:00Z", updated_at: "2026-11-26T00:00:00Z" });
      }
      if (path === "/api/v1/cities") return send(res, 200, [{ city: "Madurai", published_creators: 12 }, { city: "Chennai", published_creators: 30 }, { city: "Coimbatore", published_creators: 9 }]);
      if (path === "/api/v1/campaigns/discover") {
        lastQuery = Object.fromEntries(query);
        if (scenario.discover === "error") return fail(res, 500, "unexpected_error");
        let items = scenario.discover === "empty" ? [] : ALL_CAMPAIGNS.filter((c) => !blocked.has(c.brand_id));
        if (query.get("niche")) items = items.filter((c) => c.niches.includes(query.get("niche")));
        if (query.get("campaign_type")) items = items.filter((c) => c.campaign_type === query.get("campaign_type"));
        const start = query.get("cursor") === "page-2" ? 20 : 0;
        return send(res, 200, { items: items.slice(start, start + 20), next_cursor: start === 0 && items.length > 20 ? "page-2" : null });
      }
      const campaignMatch = path.match(/^\/api\/v1\/campaigns\/([^/]+)$/);
      if (campaignMatch && req.method === "GET") {
        const id = campaignMatch[1];
        if (scenario.campaignDelayMs) await pause(scenario.campaignDelayMs);
        if (id === "c-gone") return fail(res, 404, "campaign_not_found");
        if (id === "c-withheld") return fail(res, 451, "content_withheld");
        if (role === "brand" && BRAND_CAMPAIGNS.some((c) => c.id === id)) return send(res, 200, BRAND_CAMPAIGNS.find((c) => c.id === id));
        const found = SPECIAL[id] ?? ALL_CAMPAIGNS.find((c) => c.id === id);
        return found && !blocked.has(found.brand_id) ? send(res, 200, found) : fail(res, 404, "campaign_not_found"); // a block reads as not found
      }
      const reliabilityMatch = path.match(/^\/api\/v1\/brands\/([^/]+)\/reliability$/);
      if (reliabilityMatch) {
        const base = { brand_id: reliabilityMatch[1], brand_name_flag: null, verified_domain: null };
        if (reliabilityMatch[1] === "b-new") return send(res, 200, { ...base, status: "new_brand_no_history_yet", deals_completed: 1, deals_paid: 1, deals_unpaid: 0, currently_overdue: 1, paid_on_time_share: null, median_days_to_pay: null, distinct_creators: 1 });
        return send(res, 200, { ...base, status: "has_payment_history", deals_completed: 9, deals_paid: 8, deals_unpaid: 1, currently_overdue: 0, paid_on_time_share: 0.875, median_days_to_pay: 3, distinct_creators: 6 });
      }
      const applyMatch = path.match(/^\/api\/v1\/campaigns\/([^/]+)\/applications$/);
      if (applyMatch && req.method === "POST") {
        record("apply");
        const mode = scenario.apply;
        if (mode === "busyOnce" && writes.filter((w) => w.what === "apply").length === 1) return fail(res, 503, "service_busy", { "Retry-After": "1" });
        if (mode === "already") return fail(res, 409, "already_applied");
        if (mode === "closed") return fail(res, 409, "applications_closed");
        if (mode === "rate") return fail(res, 429, "rate_limited", { "Retry-After": "40" });
        const sent = application(`a-new-${sentApps.length + 1}`, applyMatch[1], "submitted", "2026-11-25T19:30:00Z", { pitch: body.pitch, quoted_amount_paise: body.quoted_amount_paise, text_flags: /fee|deposit/i.test(body.pitch) ? [{ field: "pitch", flag: "asks_for_money" }] : [] });
        sentApps.unshift(sent);
        return send(res, 201, sent);
      }
      if (path === "/api/v1/reports" && req.method === "POST") {
        record("report");
        const subject = `${body.subject_kind}:${body.subject_id}`;
        const existing = reports.get(subject);
        if (existing) return send(res, 200, existing); // already reported and still open: the same report, 200
        const made = { id: `r-${reports.size + 1}`, subject_kind: body.subject_kind, subject_id: body.subject_id, category: body.category, status: "open", created_at: "2026-11-26T00:00:00Z", resolved_at: null };
        reports.set(subject, made);
        return send(res, 201, made);
      }
      if (path === "/api/v1/me/blocks" && req.method === "POST") {
        record("block");
        blocked.add(body.brand_id);
        return send(res, 201, { id: `bl-${blocked.size}`, brand_id: body.brand_id, creator_id: null, name: "Kovai Organics", created_at: "2026-11-26T00:00:00Z" });
      }
      if (path === "/api/v1/applications/me") {
        if (scenario.applicationsDelayMs) await pause(scenario.applicationsDelayMs);
        if (scenario.applications === "error") return fail(res, 500, "unexpected_error");
        if (scenario.applications === "noProfile") return fail(res, 409, "creator_profile_required");
        return send(res, 200, { items: myApplications(), next_cursor: null });
      }
      if (path === "/api/v1/applications/me/feedback") {
        return send(res, 200, { as_of: "2026-11-26", applications: 6, by_status: {}, rejections: 3, rejections_by_reason: {}, most_common_reason: "budget_mismatch", quotes_compared: 4, quotes_above_budget: 3, open_campaigns_in_your_niches: 7, open_campaigns_in_your_niches_and_city: 2, has_bio: false, passport_published: false });
      }
      const withdrawMatch = path.match(/^\/api\/v1\/applications\/([^/]+)\/withdraw$/);
      if (withdrawMatch && req.method === "POST") {
        record("withdraw");
        if (scenario.withdraw === "conflict") return fail(res, 409, "application_status_conflict");
        withdrawn.add(withdrawMatch[1]);
        return send(res, 200, myApplications().find((a) => a.id === withdrawMatch[1]));
      }

      if (path === "/api/v1/creators/me" || path === "/api/v1/brands/me") {
        if (scenario.profile === "missing" && !(created && path === "/api/v1/creators/me")) return fail(res, 404, "profile_not_found");
        return send(res, 200, role === "creator" ? { id: "cr-1", display_name: "Lakshmi Loves", handle: "lakshmi" } : { id: "br-1", name: "Chennai Bakes" });
      }
      if (path === "/api/v1/campaigns" && req.method === "GET" && role === "brand") {
        if (scenario.campaigns === "error") return fail(res, 500, "unexpected_error");
        return send(res, 200, { items: scenario.campaigns === "empty" ? [] : BRAND_CAMPAIGNS, next_cursor: null });
      }
      const reportMatch = path.match(/^\/api\/v1\/campaigns\/([^/]+)\/report$/);
      if (reportMatch && role === "brand") {
        if (scenario.reports === "error") return fail(res, 500, "unexpected_error");
        let report = REPORTS[reportMatch[1]];
        // "none": the same campaigns, but no screenshot has been read yet (no readings at all).
        if (report && scenario.reports === "none") report = { ...report, deals: report.deals.map((d) => ({ ...d, results: { ...d.results, numbers: nums(), readings: 0 } })) };
        // "extraStages": the stages a contract allows that the sample does not otherwise have (review finding H2).
        if (report && scenario.extraStages && reportMatch[1] === "c-1") report = { ...report, deals: [...report.deals, reportDealFull("m-20", "draft_review", "Rahul Reels", "rahul", { fee: 450_000, due: ahead(3) }), reportDealFull("m-21", "declined", "Sanjay Shoots", "sanjay", {}), reportDealFull("m-22", "cancelled", "Preethi Plates", "preethi", {})] };
        return report ? send(res, 200, { campaign_id: reportMatch[1], status: "open", campaign_type: "paid", ...report }) : fail(res, 404, "campaign_not_found");
      }
      const memoMatch = path.match(/^\/api\/v1\/deal-memos\/([^/]+)$/);
      if (memoMatch && memoMatch[1] !== "mine" && req.method === "GET") {
        if (scenario.deal === "error") return fail(res, 500, "unexpected_error");
        const memo = memosFor(role).find((m) => m.id === memoMatch[1]);
        if (!memo) return fail(res, 404, "deal_memo_not_found");
        return send(res, 200, { created_at: "2026-10-20T10:00:00Z", accepted_at: memo.stage === "memo_sent" || memo.stage === "draft" ? null : "2026-10-22T10:00:00Z", sent_at: "2026-10-21T10:00:00Z",
          declined_at: null, cancelled_at: null, cancellation_kind: null, deliverables: "2 reels and 1 story set", deliverable_items: [{ format: "reel", platform: "instagram", quantity: 2, note: "Show the sweets being packed, in Tamil." }, { format: "story", platform: "instagram", quantity: 1, note: null }],
          approval_window_days: 3, payment_due_days: 7, cancellation_fee_paise: 100_000, disclosure_required: true, usage_rights_days: 30, draft_review: false, revision_count: 0,
          extra_terms: memo.id === "m-2" ? "Call me on 98765 43210 before posting." : null, change_request_message: null, text_flags: memo.id === "m-2" ? [{ field: "extra_terms", flag: "phone_number" }] : [], work_started_at: null, ...memo });
      }
      const payMatch = path.match(/^\/api\/v1\/deal-memos\/([^/]+)\/payment$/);
      if (payMatch) {
        const p = paymentsList().find((x) => x.deal_memo_id === payMatch[1]);
        return p ? send(res, 200, { id: p.id, deal_memo_id: p.deal_memo_id, amount_paise: p.amount_paise, currency: "INR", state: p.state, due_on: p.due_on, days_overdue: p.days_overdue, has_open_dispute: p.has_open_dispute, marked_paid_at: p.state === "paid" || p.state === "confirmed" ? "2026-10-20T06:30:00Z" : null, method: p.state === "paid" || p.state === "confirmed" ? "upi" : null, reference: p.state === "paid" ? "UTR 4521 0099 3871" : null, confirmed_at: p.state === "confirmed" ? "2026-10-21T08:00:00Z" : null, reference_auto_matchable: false, created_at: "2026-10-15T00:00:00Z", updated_at: "2026-10-20T00:00:00Z" }) : fail(res, 404, "payment_not_found");
      }
      const recordMatch = path.match(/^\/api\/v1\/deal-memos\/([^/]+)\/record$/);
      if (recordMatch) {
        const memo = memosFor(role).find((m) => m.id === recordMatch[1]);
        if (!memo) return fail(res, 404, "deal_memo_not_found");
        const broken = scenario.record === "broken";
        const entries = ["memo_sent", "memo_accepted", "work_submitted", "work_approved"].slice(0, memo.stage === "memo_sent" ? 1 : 4).map((kind, i) => ({ sequence: i + 1, kind, actor_role: i % 2 ? "creator" : "brand", actor_first_name: null, actor_account_sha256: null, facts: {}, occurred_at: `2026-10-2${i}T10:00:00Z`, recorded_at: `2026-10-2${i}T10:00:01Z`, seal: `9f2c${i}a7d1e4b6c8f0a2d4e6b8c0d2f4a6b8c0d2e4f6a8b0c2d4e6f8a0b2c4d6e8f0a1b3c5`, previous_seal: "0".repeat(64) }));
        return send(res, 200, { deal_memo_id: memo.id, algorithm: "sha256-chain", entries, intact: !broken, first_broken_sequence: broken ? 2 : null, latest_seal: entries.at(-1)?.seal ?? null, notes_unchanged: null, shipment_unchanged: null, terms_unchanged_since_accepted: memo.stage === "memo_sent" ? null : !broken });
      }
      const disputeMatch = path.match(/^\/api\/v1\/deal-memos\/([^/]+)\/payment\/dispute$/);
      if (disputeMatch && req.method === "GET") {
        return send(res, 200, { id: "dp-1", payment_status_id: "p-2", state: "open", opened_by: "creator", outcome: null, closed_at: null, created_at: "2026-10-27T09:00:00Z", response_due_on: "2026-11-03", timeline: [], updated_at: "2026-10-27T09:00:00Z" });
      }
      const proofMatch = path.match(/^\/api\/v1\/deal-memos\/([^/]+)\/proof$/);
      if (proofMatch) {
        // Work exists only on a deal whose work has started (the backend refuses proof before a memo is agreed).
        const ofMemo = memosFor(role).find((m) => m.id === proofMatch[1]);
        if (ofMemo && !["in_progress", "payment", "finished"].includes(ofMemo.stage)) return send(res, 200, []);
        if (scenario.evidence === "error") return fail(res, 500, "unexpected_error");
        // m-3 also has an older submission the brand sent back: its reading must never be shown beside approved work.
        const sentBack = proofMatch[1] === "m-3" ? [{ id: "pf-old-m-3", deal_memo_id: "m-3", status: "revision_requested", format: "reel", note: null, revision_note: "Please add the disclosure.", content_url: null, disclosure_confirmed: false, auto_approved: false, approved_at: null, content_removed_on: null, created_at: "2026-11-17T10:00:00Z", updated_at: "2026-11-18T10:00:00Z", files: [], text_flags: [] }] : [];
        // Work in progress that waits on the creator has nothing new sent yet. (m-3's approved proof, on a deal still in progress, stays:
        // the campaign's post numbers rest on it, and it also proves the mission never runs past the deal's stage.)
        if (ofMemo?.stage === "in_progress" && ofMemo.waiting_on === "creator") return send(res, 200, sentBack);
        return send(res, 200, [...sentBack, { id: `pf-${proofMatch[1]}`, deal_memo_id: proofMatch[1], status: "approved", format: "reel", note: null, revision_note: null, content_url: null, disclosure_confirmed: true, auto_approved: false, approved_at: "2026-11-20T10:00:00Z", content_removed_on: null, created_at: "2026-11-19T10:00:00Z", updated_at: "2026-11-20T10:00:00Z", files: [], text_flags: [] }]);
      }
      const filesMatch = path.match(/^\/api\/v1\/deal-memos\/([^/]+)\/proof\/([^/]+)\/files$/);
      if (filesMatch) {
        if (filesMatch[2] === "pf-old-m-3") return send(res, 200, [{ id: "pff-old", content_type: "image/png", status: "cleaned", size_bytes: 600, rejection_reason: null, url: null, url_expires_at: null,
          reading: { status: "read", platform: "instagram", handle: "someone.else", post_date: "2026-11-01", numbers: nums({ views: 999_999 }), abbreviated: [], checks: { date_within_deal: false, handle_matches: false, numbers_consistent: false }, stated_followers: null, stated_average_views: null, views_against_stated: null, source: "read_from_screenshots", read_at: "2026-11-17T11:00:00Z", creator_marked_at: null, creator_note: null } }]);
        const deal = Object.values(REPORTS).flatMap((r) => r.deals).find((d) => d.deal_memo_id === filesMatch[1]);
        const numbers = deal?.results.numbers ?? nums();
        const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="360" height="520" viewBox="0 0 360 520"><rect width="360" height="520" fill="#f3f3f1"/><text x="180" y="250" text-anchor="middle" font-family="sans-serif" font-size="20" fill="#3b3b39">Sample screenshot</text><text x="180" y="282" text-anchor="middle" font-family="sans-serif" font-size="14" fill="#6b6b68">Post insights</text></svg>`;
        return send(res, 200, [{ id: `pff-${filesMatch[1]}`, content_type: "image/svg+xml", status: "cleaned", size_bytes: 600, rejection_reason: null, url: `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`, url_expires_at: "2099-01-01T00:00:00Z",
          reading: { status: "read", platform: "instagram", handle: deal?.creator.handle ?? null, post_date: "2026-11-19", numbers, abbreviated: [], checks: { date_within_deal: true, handle_matches: deal?.creator.handle !== "meera" ? true : false, numbers_consistent: true }, stated_followers: 12_000, stated_average_views: 8_000, views_against_stated: numbers.views ? Math.round((numbers.views / 8_000) * 10) / 10 : null, source: "read_from_screenshots", read_at: "2026-11-19T11:00:00Z", creator_marked_at: null, creator_note: null } }]);
      }
      if (path === "/api/v1/notifications/unread-count") return send(res, 200, { unread: scenario.unread });
      if (path === "/api/v1/payments/mine/totals") {
        if (scenario.totals === "error") return fail(res, 500, "unexpected_error");
        const z = { amount_paise: 0, count: 0, currency: "INR" };
        if (scenario.totals === "zero") return send(res, 200, { as_of: "2026-10-28", to_pay: z, overdue: z, awaiting_confirmation: z, finished: z });
        return send(res, 200, { as_of: "2026-10-28", to_pay: { amount_paise: 1_150_000, count: 2, currency: "INR" }, overdue: { amount_paise: 650_000, count: 1, currency: "INR" }, awaiting_confirmation: { amount_paise: 700_000, count: 1, currency: "INR" }, finished: { amount_paise: 12_500_000, count: 9, currency: "INR" } });
      }

      if (path === "/api/v1/deal-memos/mine") {
        if (scenario.deals === "error") return fail(res, 500, "unexpected_error");
        if (scenario.deals === "empty") return send(res, 200, { items: [], next_cursor: null });
        return send(res, 200, { items: memosFor(role), next_cursor: null });
      }
      if (path === "/api/v1/payments/mine") {
        if (scenario.deals === "empty") return send(res, 200, { items: [], next_cursor: null });
        return send(res, 200, { next_cursor: null, items: paymentsList() });
      }
      if (path === "/api/v1/me/attention") {
        if (scenario.attention === "error") return fail(res, 500, "unexpected_error");
        if (scenario.busyOnce && calls[path] === 1) return fail(res, 503, "service_busy", { "Retry-After": "1" });
        const item = (kind, extra) => ({ kind, memo_id: null, application_id: null, campaign_id: null, proof_id: null, session_id: null, counterparty: null, campaign_title: null, amount_paise: null, currency: null, count: null, days_left: null, due_on: null, device_label: null, device_platform: null, domain: null, signed_in_at: null, signed_in_with: null, ...extra });
        const creator = [
          item("new_sign_in", { session_id: "s-1", device_label: "Chrome on Windows", device_platform: "web" }),
          item("confirm_payment", { memo_id: "m-1", counterparty: "Chennai Bakes", campaign_title: "Diwali sweets reel", amount_paise: 700_000, currency: "INR", days_left: 0, due_on: "2026-10-28" }),
          item("deliver_work", { memo_id: "m-2", counterparty: "Madurai Masala Co.", campaign_title: "Spice box unboxing", days_left: -3, due_on: "2026-10-25" }),
          item("resubmit_work", { memo_id: "m-3", counterparty: "Tanjore Coffee", campaign_title: "Filter coffee tasting", days_left: 2, due_on: "2026-10-30" }),
          item("answer_memo", { memo_id: "m-4", counterparty: "Kovai Organics", campaign_title: "Millet snacks launch", amount_paise: 500_000, currency: "INR", days_left: 9, due_on: "2026-11-06" }),
          item("answer_invitation", { application_id: "a-1", counterparty: "Karur Kitchenware", campaign_title: "Kolu set styling" }),
          item("upi_change_pending", { days_left: 1, due_on: "2026-10-29" }),
        ];
        const brand = [
          item("review_applications", { campaign_id: "c-1", campaign_title: "Diwali sweets reel", count: 3 }),
          item("review_proof", { memo_id: "m-5", counterparty: "priya", campaign_title: "Diwali sweets reel", days_left: 2, due_on: "2026-10-30" }),
          item("pay_creator", { memo_id: "m-6", counterparty: "suresh", campaign_title: "Spice box unboxing", amount_paise: 650_000, currency: "INR", days_left: -2, due_on: "2026-10-26" }),
          item("draft_memo", { application_id: "a-2", campaign_id: "c-2", counterparty: "karthik", campaign_title: "Filter coffee tasting" }),
        ];
        const items = scenario.attention === "empty" ? [] : role === "creator" ? creator : brand;
        return send(res, 200, { role, as_of: "2026-10-28", total: items.length, truncated: false, counts: {}, items });
      }
    }
    if (req.url === "/api/v1/auth/otp/request") {
      if (body.phone === "+919000000429") return fail(res, 429, "rate_limited", { "Retry-After": "45" });
      return send(res, 202, { expires_in_seconds: 300 });
    }
    if (req.url === "/api/v1/auth/otp/verify") {
      lastForwardedFor = req.headers["x-forwarded-for"] ?? null;
      if (body.code === "429429") return fail(res, 429, "rate_limited", { "Retry-After": "30" });
      if (body.code !== "123456") return fail(res, 400, "otp_invalid");
      return send(res, 200, grant(body.role, true));
    }
    if (req.url === "/api/v1/auth/refresh") {
      refreshCalls += 1;
      if (scenario.refreshBusy) return fail(res, 503, "service_busy", { "Retry-After": "1" }); // the backend unreachable or busy; the login still valid
      if (refreshDelayMs) await pause(refreshDelayMs);
      const token = body.refresh_token;
      if (used.has(token)) { reuseDetected = true; valid.clear(); return fail(res, 401, "refresh_reused"); }
      const role = valid.get(token);
      if (!role) return fail(res, 401, "refresh_invalid");
      valid.delete(token); used.add(token);
      return send(res, 200, grant(role, false));
    }
    if (req.url === "/api/v1/auth/logout") { valid.delete(body.refresh_token); res.writeHead(204, cors); return res.end(); }
    fail(res, 404, "not_found");
  });
}).listen(port, () => console.log(`mock api on ${port}`));
