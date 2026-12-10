// Lighthouse CI (D-171, D-198): the lab budgets of docs/standards/frontend.md section 4, failing the build.
// Lighthouse's default mobile run throttles to about 1.6 Mbps down and 150 ms round trip with a slowed CPU,
// which is the standard's reference network (section 3). Each page runs five times and every assertion,
// the four category scores included, judges the median of the five (lhci's default for a score is the best
// run, which would let one lucky run pass a page), so one noisy run neither passes nor fails a page on its own.
// Five, not three, since D-222: on 10 December 2026 a noisy run of three (0.82, 0.93 and 1.00, nothing in
// the page changed) failed a line its median had met in the 23 runs before. Google's own guidance: "The median
// Lighthouse score of 5 runs is twice as stable as 1 run" (github.com/GoogleChrome/lighthouse,
// docs/variability.md, read 10 December 2026). The lines are unchanged.
//
// A RATCHET (Adhi, 18 November 2026, D-198). The first measurement (the same day, on a laptop) found both
// pages far over the targets, so the check blocks at today's numbers: a page that gets worse fails, and every
// change that improves a page lowers its line here, never raises it. TARGET is the standard's bar; a line may
// only move toward it (scripts/check-lighthouse-ratchet.mjs fails CI otherwise). When a page meets its target,
// its RATCHET line is deleted and TARGET is what it holds.
//
// Pages: the public ones a stranger lands on. The signed-in screens are judged by the browser tests
// (accessibility, every state) until a signed-in Lighthouse run is wired to the stand-in backend.

// TBT 200 ms is web.dev's "good" line on average mobile hardware (frontend.md section 4). JavaScript is in
// bytes, compressed, as Lighthouse counts it: 50 KiB for a public page, 150 KiB for any other route.
const BUDGET = {
  performance: 0.95, accessibility: 1, bestPractices: 1, seo: 1,
  lcpMs: 2000, cls: 0.05, tbtMs: 200,
};
const TARGET = {
  landing: { ...BUDGET, scriptBytes: 50 * 1024 },
  signIn: { ...BUDGET, scriptBytes: 150 * 1024 },
};

// Measured by CI's runner on 18 November 2026 at 20:44 UTC, commit c58ed56, run 44394108624 (job 135119280196),
// the median run printed by scripts/lighthouse-summary.mjs: landing Performance 100, Best practices 100,
// LCP 754 ms, TBT 44 ms, script 159,800 bytes; sign-in 100, 96, 793 ms, 47 ms, 154,941 bytes; Accessibility and SEO 100 on both. Every line CI already
// meets holds the TARGET itself. Only what misses is ratcheted: both pages' JavaScript (sizes do not vary
// between runs, so each line is the measured size rounded up to the next KiB) and sign-in's Best practices.
// (A laptop, loaded with other tests, measured about 3.3 times the JavaScript and far slower timings on
// 18 November; that difference is not explained, so laptop figures are never used for these lines.)
// Lowered 9 December 2026 (D-219): CI on 1d8de42 (run 48307083224) measured the landing at 159,737 bytes and sign-in
// at 154,677, after the landing's copy left the catalogue the browser downloads; landing 157 KiB to 156, sign-in's
// 152 KiB already the measured size rounded up.
const RATCHET = {
  landing: { ...TARGET.landing, scriptBytes: 156 * 1024 },
  signIn: { ...TARGET.signIn, bestPractices: 0.96, scriptBytes: 152 * 1024 },
};

const median = { aggregationMethod: "median" };
const assertionsFor = (r) => ({
  "categories:performance": ["error", { minScore: r.performance, ...median }],
  "categories:accessibility": ["error", { minScore: r.accessibility, ...median }],
  "categories:best-practices": ["error", { minScore: r.bestPractices, ...median }],
  "categories:seo": ["error", { minScore: r.seo, ...median }],
  "largest-contentful-paint": ["error", { maxNumericValue: r.lcpMs, ...median }],
  "cumulative-layout-shift": ["error", { maxNumericValue: r.cls, ...median }],
  // INP needs a real person's taps; in the lab its stand-in is the main thread's blocking time.
  "total-blocking-time": ["error", { maxNumericValue: r.tbtMs, ...median }],
  // JavaScript a page sends on first load (section 4).
  "resource-summary:script:size": ["error", { maxNumericValue: r.scriptBytes, ...median }],
});

module.exports = {
  TARGET,
  RATCHET,
  ci: {
    collect: {
      url: ["http://127.0.0.1:3100/", "http://127.0.0.1:3100/sign-in"],
      numberOfRuns: 5,
      settings: { chromeFlags: "--no-sandbox --headless=new" },
    },
    assert: {
      assertMatrix: [
        { matchingUrlPattern: "3100/$", assertions: assertionsFor(RATCHET.landing ?? TARGET.landing) },
        { matchingUrlPattern: "/sign-in$", assertions: assertionsFor(RATCHET.signIn ?? TARGET.signIn) },
      ],
    },
    upload: { target: "filesystem", outputDir: ".lighthouseci" },
  },
};
