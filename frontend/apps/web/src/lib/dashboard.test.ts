import { strict as assert } from "node:assert";
import { test } from "node:test";
import { addNumbers, applicantsOf, comingUp, daysUntil, formatCount, headlineOf, ongoing, openDeals, percent, performanceOf, postsOf, progressOf, share, type Numbers, type Report } from "./dashboard.ts";
import type { Memo } from "./deals.ts";

const none: Numbers = { views: null, reach: null, impressions: null, likes: null, comments: null, saves: null, shares: null };
const counts = { submitted: 0, shortlisted: 0, accepted: 0, rejected: 0, withdrawn: 0, invited: 0, declined: 0 };
const deal = (stage: string, results: Partial<{ numbers: Partial<Numbers>; readings: number; wrong: number; abbreviated: boolean }> = {}) => ({
  deal_memo_id: `d-${Math.random()}`, stage, creator: { display_name: "Meena", handle: "meena" }, content_url: null,
  results: { numbers: { ...none, ...results.numbers }, readings: results.readings ?? 0, readings_marked_wrong: results.wrong ?? 0, includes_abbreviated: results.abbreviated ?? false, source: "screenshot" },
});
const report = (o: { applications?: Partial<typeof counts>; deals?: number; agreed?: number; finished?: number; list?: ReturnType<typeof deal>[] }): Report =>
  ({ totals: { applications: { ...counts, ...o.applications }, deals: o.deals ?? 0, deals_agreed: o.agreed ?? 0, deals_finished: o.finished ?? 0 }, deals: o.list ?? [] }) as unknown as Report;

test("a share with nothing to divide is null, never zero percent", () => {
  assert.equal(share(0, 0), null);
  assert.equal(percent(share(0, 0)), null);
  assert.equal(percent(share(0, 4)), 0);
  assert.equal(percent(share(1, 3)), 33);
  assert.equal(percent(share(199, 200)), 99, "one step still open is never shown as 100%");
  assert.equal(percent(share(1, 250)), 1, "one step done is never shown as 0%");
  assert.equal(percent(share(7, 3)), 100, "counts that disagree never draw past the end");
  assert.equal(percent(share(3, 3)), 100);
});

test("the four steps add up across campaigns, from what the API counted", () => {
  const a = report({ applications: { submitted: 2, shortlisted: 1, accepted: 1, rejected: 1, withdrawn: 9 }, deals: 3, agreed: 2, finished: 1, list: [deal("payment"), deal("finished"), deal("in_progress")] });
  const b = report({ applications: { submitted: 1 }, deals: 0 });
  const p = progressOf([a, b]);
  assert.deepEqual(p.applications, { done: 3, of: 6 }, "withdrawn applications are not counted; shortlisted, accepted and rejected are looked at");
  assert.deepEqual(p.memos, { done: 2, of: 3 });
  assert.deepEqual(p.work, { done: 2, of: 2 }, "approved work is a deal at payment or finished");
  assert.deepEqual(p.paid, { done: 1, of: 2 });
  assert.equal(applicantsOf([a, b]), 6);
  assert.deepEqual(progressOf([]), { applications: null, memos: null, work: null, paid: null });
});

test("only open and closed campaigns are ongoing, newest first, at most six", () => {
  const c = (id: string, status: string, updated_at: string) => ({ id, status, updated_at });
  const list = [c("a", "draft", "2026-11-01"), c("b", "open", "2026-11-02"), c("c", "cancelled", "2026-11-09"), c("d", "closed", "2026-11-05"), ...["e", "f", "g", "h", "i"].map((id, i) => c(id, "open", `2026-10-0${i + 1}`))];
  assert.deepEqual(ongoing(list).map((x) => x.id), ["d", "b", "i", "h", "g", "f"]);
});

test("a number nobody reported stays null; one some reported is the sum of those", () => {
  const sum = addNumbers([{ ...none, views: 100, likes: 5 }, { ...none, views: 50 }, { ...none, reach: 70 }]);
  assert.equal(sum.views, 150);
  assert.equal(sum.likes, 5);
  assert.equal(sum.reach, 70);
  assert.equal(sum.saves, null, "no screenshot showed saves: null, not 0");
  assert.deepEqual(addNumbers([]), none);
});

test("a deal whose screenshots said nothing is not a post of zeros", () => {
  const r = report({ list: [deal("finished", { numbers: { views: 900 }, readings: 2, abbreviated: true, wrong: 1 }), deal("finished"), deal("in_progress")] });
  const posts = postsOf(r);
  assert.equal(posts.length, 1);
  assert.equal(posts[0]?.approximate, true);
  assert.equal(posts[0]?.markedWrong, 1);
  const total = performanceOf([r, report({ list: [deal("finished", { numbers: { views: 100, likes: 4 }, readings: 1 })] })]);
  assert.equal(total.posts, 2);
  assert.equal(total.readings, 3);
  assert.equal(total.numbers.views, 1000);
  assert.equal(total.approximate, true);
  assert.deepEqual(performanceOf([]).numbers, none);
});

test("a post's headline is its views, or its reach when no views were shown, or nothing", () => {
  assert.deepEqual(headlineOf({ ...none, views: 10, reach: 99 }), { key: "views", value: 10 });
  assert.deepEqual(headlineOf({ ...none, reach: 99 }), { key: "reach", value: 99 });
  assert.equal(headlineOf(none), null);
  assert.deepEqual(headlineOf({ ...none, views: 0 }), { key: "views", value: 0 }, "a reported zero is a zero");
});

test("counts read the Indian way", () => {
  assert.equal(formatCount(950), "950");
  assert.equal(formatCount(48_200), "48.2K");
  assert.equal(formatCount(1_250_000), "12.5L");
});

test("days run in Tamil Nadu dates, across month and year ends", () => {
  assert.equal(daysUntil("2026-12-02", "2026-11-28"), 4);
  assert.equal(daysUntil("2027-01-01", "2026-12-31"), 1);
  assert.equal(daysUntil("2026-11-27", "2026-11-28"), -1);
  assert.equal(daysUntil("2026-11-28", "2026-11-28"), 0);
});

const memo = (id: string, stage: string, over: Partial<Memo> = {}): Memo => ({ id, stage, waiting_on: "creator", work_due_on: null, content_due_on: null, updated_at: "2026-11-01", ...over }) as unknown as Memo;

test("coming up: deals whose work is still to come, nearest first, yours marked; finished, paying and drafts left out", () => {
  const memos = [
    memo("far", "in_progress", { work_due_on: "2026-12-20" }),
    memo("near", "in_progress", { content_due_on: "2026-11-30", waiting_on: "brand" }),
    memo("late", "agreed", { work_due_on: "2026-11-25" }),
    memo("done", "finished", { work_due_on: "2026-11-29" }),
    memo("paying", "payment", { work_due_on: "2026-11-01" }),
    memo("draft", "draft", { work_due_on: "2026-11-29" }),
    memo("undated", "memo_sent"),
  ];
  const next = comingUp(memos, "creator", "2026-11-28");
  assert.deepEqual(next.map((x) => x.memo.id), ["late", "near", "far"]);
  assert.deepEqual(next.map((x) => x.days), [-3, 2, 22]);
  assert.deepEqual(next.map((x) => x.yours), [true, false, true]);
  assert.equal(comingUp(memos, "creator", "2026-11-28", 1).length, 1);
  assert.equal(openDeals(memos), 5, "a deal at payment is still open, but its work date no longer counts as coming up");
});

import { closedOf, engagementOf, funnelOf, isMetric, rankPosts, shownIn, stageCountsOf, type Post } from "./dashboard.ts";

test("engagement is calculated from what was read, and only when there is enough to calculate it", () => {
  assert.deepEqual(engagementOf({ ...none, views: 1000, likes: 80, comments: 10, saves: 5, shares: 5 }), { rate: 0.1, partial: false });
  assert.deepEqual(engagementOf({ ...none, views: 1000, likes: 100 }), { rate: 0.1, partial: true }, "saves and shares were not shown, so the real rate is at least this");
  assert.deepEqual(engagementOf({ ...none, reach: 500, comments: 50 }), { rate: 0.1, partial: true }, "no views on the screenshot: over the reach");
  assert.equal(engagementOf({ ...none, views: 1000 }), null, "no likes or comments shown: nothing to calculate");
  assert.equal(engagementOf({ ...none, likes: 50 }), null, "no views or reach: nothing to divide by");
  assert.equal(engagementOf({ ...none, views: 0, likes: 5 }), null, "a base of zero is not divided by");
  assert.deepEqual(engagementOf({ ...none, views: 100, likes: 0, comments: 0 }), { rate: 0, partial: true }, "zero likes that WERE read is zero");
});

const post = (id: string, n: Partial<Numbers>): Post => ({ dealId: id, creator: id, handle: id, numbers: { ...none, ...n }, readings: 1, markedWrong: 0, approximate: false, link: null });

test("posts rank by the chosen figure; one that did not show it goes last with no value", () => {
  const ranked = rankPosts([post("a", { views: 10 }), post("b", {}), post("c", { views: 50 }), post("d", { views: 0 })], "views");
  assert.deepEqual(ranked.map((r) => r.post.dealId), ["c", "a", "d", "b"]);
  assert.deepEqual(ranked.map((r) => r.value), [50, 10, 0, null]);
  assert.deepEqual(rankPosts([post("a", { likes: 3 }), post("b", { likes: 9 })], "likes").map((r) => r.post.dealId), ["b", "a"]);
});

test("the metric from the address is one we know, or none", () => {
  assert.equal(isMetric("views"), true);
  assert.equal(isMetric("impressions"), false);
  assert.equal(isMetric(null), false);
});

test("the funnel and the stage strip list every step, zeros included", () => {
  const r = report({ applications: { submitted: 2, accepted: 1, withdrawn: 7 }, list: [deal("agreed"), deal("in_progress"), deal("in_progress"), deal("cancelled")] });
  assert.deepEqual(funnelOf(r).map((f) => f.count), [2, 0, 1, 0], "withdrawn is left out");
  assert.deepEqual(stageCountsOf(r).map((s) => `${s.stage}:${s.count}`), ["memo_sent:0", "agreed:1", "draft_review:0", "in_progress:2", "payment:0", "finished:0"]);
  assert.equal(closedOf(r), 1, "the cancelled deal is counted apart, not lost");
  const reviewing = report({ list: [deal("draft_review"), deal("declined")] });
  assert.deepEqual(stageCountsOf(reviewing).find((s) => s.stage === "draft_review")?.count, 1, "a deal whose draft is under review has its own stage");
  assert.equal(closedOf(reviewing), 1);
});

import { averageEngagement, formatPercent } from "./dashboard.ts";

test("the average engagement counts only posts with enough shown, and says if any was partial", () => {
  const a = post("a", { views: 1000, likes: 100, comments: 0, saves: 0, shares: 0 }); // 10%, complete
  const b = post("b", { views: 1000, likes: 300 }); // 30%, partial
  const c = post("c", { views: 1000 }); // nothing to calculate
  assert.deepEqual(averageEngagement([a, b, c]), { rate: 0.2, partial: true, count: 2 });
  assert.deepEqual(averageEngagement([a]), { rate: 0.1, partial: false, count: 1 });
  assert.equal(averageEngagement([c]), null);
  assert.equal(averageEngagement([]), null);
  assert.equal(formatPercent(0.0912), "9.1%");
});

test("a total says how many posts it comes from", () => {
  const posts = [post("a", { views: 10, saves: 1 }), post("b", { views: 5 }), post("c", {})];
  assert.deepEqual(shownIn(posts, "views"), { count: 2, of: 3 });
  assert.deepEqual(shownIn(posts, "saves"), { count: 1, of: 3 });
  assert.deepEqual(shownIn([], "views"), { count: 0, of: 0 });
});

test("a deal whose draft is under review is still coming up; one at payment is not", () => {
  const next = comingUp([memo("r", "draft_review", { work_due_on: "2026-12-01" }), memo("p", "payment", { work_due_on: "2026-12-02" })], "creator", "2026-11-28");
  assert.deepEqual(next.map((x) => x.memo.id), ["r"]);
});
