# The dashboards (Today) and the campaign view, for creators and for brands

**Status: Approved by Harish, 28 November 2026 (D-210, D-211, HD-010). Today for both roles and the brand's Campaigns and campaign page are built and approved; the creator's own campaign view and creating a campaign are not built yet.** Harish's words are HD-007 and his message of 28 November (below); the look is D-209.

## What Harish asked for

"i need both the creator and brand to have dashboard. The brand should be able to view the collab status and the insights of the reel or post performing which is posted by the creator or posted in colab... and every information about the campaign and ongoing campaign should be able to be viewed by both creator and brands... use the reference i gave you now and the yellow one (frontend/prototypes/dashboard.html) and make a new one out of these... it shouldn't spoil the aesthetics of the website."

## 1. What is built, in this order, one page at a time with his yes (HD-006)

1. **Today, for a creator** and **Today, for a brand**: `/app`, one page that shows the one for the signed-in role.
2. **A campaign page, for both roles**: `/app/campaigns/{id}` (brand) and the same information read-only on `/app/discover/{id}` (creator, already built, extended with their own deal).

The look is the merge: the new reference's pill menu, white cards on the mint tint, lime, sage, big light figures; and the yellow prototype's content and structure (a dark "needs you" task card, a next-due ring, a row of progress bars, a figures row, a calendar, "campaign details" in sections). The prototype's butter yellow becomes lime; its cream becomes the tint.

### Creator's Today
Greeting and three figures (confirmed this month, on its way, open deals); **Needs you** (the dark card: up to five attention items with their one button); **Next due** (the ring with days left); **Coming up** (dates of deals); **Your applications** (status of each); **How brands pay** (each brand's payment record, shown only where the backend has one); **Your numbers** (what the screenshots you sent said, per post, with "read from your screenshot"). A design slot holds the large card the reference uses a photograph for.

### Brand's Today
Greeting and figures (creators applied, deals open, to mark as paid); the progress row (applications reviewed, memos agreed, work approved, paid and confirmed: from the campaign summary); **Needs you** (dark card); **Campaigns at a glance** (each ongoing campaign with its stage counts); **Collaborations** (each deal: creator, stage, whose move it is, due date); **Performance** (the numbers the creators' screenshots showed, per post and per campaign); **Payments** (to mark as paid, with totals).

### Campaign page (both roles)
Everything about the campaign: pay, deliverables, description, cities, niches, closing date, status; for a brand also applicants by status, deals by stage and the per-deal results; for a creator, their own application or deal and the brand's payment record. Both see the same facts about the campaign itself.

## 2. The data limit, stated plainly (decision needed)

**The backend has no live post performance.** Instagram and YouTube connections are built but **switched off** until Meta's App Review and Google's verification (BACKEND_COMPLETE.md). What exists is the numbers **read from the creator's proof screenshot** (views, reach, impressions, likes, comments, saves, shares), per file on each approved deal and summed per campaign (`GET /campaigns/{id}/report`), labelled by the contract and D-070 as **"Read from screenshots, never verified"**: a screenshot can be edited, and a creator can mark a reading wrong (those are left out). So:

- Performance is shown **per post and per campaign totals, not as a daily graph** (there is no time series; the prototype's "Reach, last 7 days" cannot be built from this data and will not be faked).
- Every figure says where it came from. A figure shown in abbreviated form on the screenshot (12.5K) is marked as not exact. `null` is never shown as zero.
- When Instagram is connected for real, the same cards switch to verified numbers; nothing else changes (one place in `src/lib`).

## 3. API each page reads (all exist; nothing new is asked of Adhi)

`GET /me/attention`, `GET /campaigns`, `GET /campaigns/{id}/summary`, `GET /campaigns/{id}/report`, `GET /deal-memos/mine`, `GET /payments/mine`, `GET /payments/mine/totals`, `GET /applications/me`, `GET /brands/{id}/reliability`, `GET /creators/{id}/delivery-record`, `GET /deal-memos/{id}/proof` and its files' readings. Brand names and campaign titles are on every memo (R1, D-153).

Gaps, filed as requests rather than worked around: a creator's own results summed over all their deals in one call (today one call per proof); the campaign id on a memo row if it is not carried; a brand's list of all open deals with creator names (R2 gives applicants only).

## 4. The twelve dimensions

- **Quality:** each state of each page screenshotted and checked (loading, empty, error, partly done, all clear); the existing accessibility checks (WCAG 2.2 AA, 7:1) in light and dark at both widths for both roles; unit tests for every rule (what counts as "needs you", the progress shares, the performance sums, `null` never zero); the rules broken on purpose; an independent review before merge.
- **Novelty:** not yet researched: the strongest competitor's campaign-performance view will be looked up, dated and set beside ours when the page is shown, and no claim about it is made until then. What is ours by design: a number always says where it came from; a creator sees a brand's payment record and a brand sees a creator's delivery record; the whole deal sits on one sealed record. Its limit today: numbers come from screenshots.
- **Architecture:** frontend only: `src/components/today/`, a new `src/components/dashboard/` for shared parts (figure, ring, split bar, dotted bars), pages under `src/app/app/`. No backend change.
- **Research:** the references are the COREHR dashboard (Dribbble, Harish's image) and our own prototype; the benchmark for each card is named when the page is shown.
- **Security:** a creator never sees another creator's numbers or a brand's private data; a brand sees only deals and proof on its own campaigns. Both are enforced by the backend; the client only shows what comes back.
- **Privacy and law:** performance numbers are creators' own screenshots' contents; never labelled "verified" (D-070, `legal.md` section 1 rule 3). No personal data beyond what the API already sends the party. People appear as names and initials, never photographs (D-142).
- **Trust and safety:** report and block stay one tap from anything another party sent (D-207). A creator can mark a reading wrong; a brand sees those counted apart.
- **Performance:** each page makes its calls in parallel (never a chain), within the budgets; the signed-in JavaScript (about 215 KB compressed against 150 KB) is measured again and reported; charts are drawn with CSS and SVG, no chart library.
- **Design:** this document and the screenshots shown before each page is built on.
- **Business:** brands see what their campaign achieved and what is left to do on one page; creators see what needs them and what they are owed. Cost: the performance numbers rely on creators sending screenshots.
- **Reliability:** every card has its own loading, empty and error state, so one failed call does not blank the page; retries follow the standard (busy is retried, 429 never).
- **Maintainability:** one `Figure`, `Ring`, `SplitBar`, `DotBars` and `Card` used by both roles; all words in the message catalogue; rules in `src/lib/` with tests.

## 5. Gates, risks, undo

- **Gates:** scope (adds the campaign page and performance cards to the approved plan); no dependency, database, CI or backend change.
- **Risks:** the screenshot-only performance data is thin and will look sparse until creators send proofs; seeded data in the local backend has few readings, so screenshots of this page use the stand-in's sample data and say so.
- **Undo:** its own branch work on `feature/website-structure`; nothing merges without Harish's approval of each page.

## 6. Built on 28 November 2026 (Today, both roles), and what differs from section 1

Built: the signed-in menu is now the pill menu across the top (a button and a full-screen menu on a phone), no sidebar and no tab bar. A creator's Today has the three figures, Needs you (the dark card), Next due (the ring), Coming up, Your applications and Payments. A brand's Today has the three figures, the four progress bars, Needs you, Collaborations, Post performance, Your campaigns, Next due and Payments. Rules in `src/lib/dashboard.ts` (9 tests); cards in `src/components/dashboard/`.

Differences from the plan, stated plainly:
- **Not built, on the creator's Today: "How brands pay" and "Your numbers".** Each needs one call per brand or per proof; they wait for an aggregated read (a request for Adhi, listed in D-210).
- **A brand's "collaborations" list shows open deals only** (memo sent, agreed, in progress, payment), not finished ones, which are on the Deals page.
- **"Coming up" leaves out deals at the payment stage**: their work date means nothing once the work is delivered (found while checking the first screenshots).
- **The picture card is an optional design slot** (`today.feature`): it is not drawn until a design is added, so the dashboard never shows an empty panel.
- **The campaign page for both roles** is the next page, shown after this one is approved.

## 7. Built on 28 November 2026 (the brand's Campaigns and campaign page, D-211)

Built: `/app/campaigns` (filter chips with counts, a card per campaign showing its status, pay, closing date, applications and deals finished; a guided "four steps" card when a brand has none) and `/app/campaigns/{id}` with three sections kept in the address (`?tab=`): **Overview** (figures, four progress bars, applications funnel, deals by stage, the campaign's terms, the money), **Creators** (every collaboration with stage, fee, dates, payment and the post's headline number; filter by stage), **Insights** (six figures as buttons with their totals; posts ranked by the figure picked, bars growing into place; average engagement, calculated and labelled; selecting a post opens its numbers, the backend's checks and the screenshot). Brand Today shows a "first steps" card until a campaign exists.

Departures from section 1: the creator's own view of a campaign (their application or deal beside the brand's facts) is still `/app/discover/{id}` as built in D-206, not yet extended; creating a campaign (`/app/campaigns/new`) is still the "being built" page.

## 8. The independent review of 28 November 2026, and what was done

A fault-finder read the whole change (`5e32ee9..155527e`) and tried to break it: no Critical, 3 High, 10 Medium, 7 Low. Each, with what was done:

- **H1** the phone menu stayed open after a tap: it now closes on a tap and on any page change; a test taps a place, and the current page, and checks it closes.
- **H2** stages the contract defines (`draft_review`, declined, cancelled) showed raw keys or vanished, from the stage strip, the creators list, Coming up, the collaborations list and (an older bug) the Deals board: every stage now has words; `draft_review` is its own step on the campaign page and sits in In progress on the board; declined and cancelled are counted apart. Tests with a scenario that adds those stages.
- **H3** a failed read showed as 0: the figure shows "–" when no report could feed it, and the dashboard says how many campaigns failed, with a retry.
- **M1** Insights left out the honesty notes: rounded figures and readings marked wrong are now said on the tab; the highest engagement says "at least" when partial.
- **M2** totals from some posts looked complete: each total says "from k of n posts" when not every post showed it; the dashboard says when it covers only the six newest ongoing campaigns; "Creators applied" is now "Applications received".
- **M3** the checks read like verification, and sent-back submissions could appear: the section is now "How it compares with our records" (Agrees, Does not agree, Not compared, and "not that it is true"); only approved proofs are shown; a reading the creator marked wrong says so on the reading itself.
- **M4** two WCAG failures (a button name not matching its visible text, an invalid definition list): fixed.
- **M5** the accessibility test never saw the new screens: it now opens the campaign page's three sections, a post sheet and the phone menu in all eight views, and waits for the data before judging.
- **M6** the design-slot promise was stronger than its proof: a popover or a dialog inside a slot (the browser's top layer) is now refused by CSS and the browser test opens both in every slot; a design that throws shows nothing instead of taking the page down (an error boundary; not test-proven, as no design exists yet to throw); the source rules are functions with failing cases of their own, cover the registry's imports and a `className={...}`; the browser test also covers the signed-in dashboard.
- **M7** call counts: reports are kept five minutes and not re-read on focus (the backend allows 20 a minute); a failed campaign report can be retried. The fan-out itself is a request for Adhi (R15). The post sheet's two-step read (proofs, then their files) stays: it happens only when a post is opened, after its numbers are already on screen.
- **M8** JavaScript: measured by the review on the production build: the brand's Today 248,467 bytes, the campaign Insights page 264,295 bytes, both over the 150 KiB signed-in budget (the older screens were about 215 KB). Not fixed in this change; it stays the separate item proposed on 26 November. The landing page is within its ratchet (158,799 of 160,768 bytes).
- **M9** the stand-in did not match the contract: report rows now carry every required field and the contract's `source` value; a sent-back proof is in the sample; deal stages the sample lacked are a scenario. Images in the stand-in are still `data:` URLs (the contract's are signed https links).
- **M10** process: Home stopped linking to pages that do not exist and stopped showing empty design boxes (tests for both); the "New campaign" buttons still lead to the kind "being built" page; Home in the new look is still not approved by Harish; the ranking question is put to both founders in D-211.
- **Low:** percentages never show an unfinished step as 100% or a started one as 0%, and never draw past the end; the funnel's last segment no longer matches its track; the cache is cleared when the account changes (defensive: today a new account can only arrive after a sign-out, which already clears); unused words removed; this file and `docs/FRONTEND_COMPLETE.md` brought up to date. Not changed: the engagement average mixes posts measured over views and over reach (it says which base it uses); the footer's year is set at build.

## 9. The independent review of 3 December 2026 (the Deals redesign, D-213), and what was done

A separate reviewer, told to find faults, read the whole change: 3 High, 10 Medium and 16 Low findings. It also mutated the mission rules 13 times, and 10 of those mutations survived the tests. It is not the other founder's review; Adhi has not reviewed this change.

- **H1** a finished barter deal ticked "Payment confirmed" with no payment: fixed. A barter deal has no payment checkpoint (five checkpoints, said in words), with a test.
- **H2** "Sealed & finished" and "Mission complete" showed while the record was still loading or had failed to load: fixed. Sealed means the record was read and holds together. Until then the objective says "Checking the sealed record…", "could not be checked", or "does not hold together". Unit and browser tests cover each.
- **H3** the drawer called a payment late after the brand had marked it paid: fixed. One rule (`dueFor` with `OWED`) now serves the list and the drawer, with a test per payment state.
- **M4** the work countdown ran on after the work was with the brand: fixed. Only the creator's own work has a deadline here.
- **M5** the checkpoint words: "Draft submitted" and "Approved & live" are Harish's words from his brief (HD-011). The reviewer points out that the checkpoint is the creator's proof of work, not only a draft, and that no field says the post is live. Asked of Harish: on 4 December 2026 he chose **"Work submitted" and "Work approved"**, which say only what the API knows (recorded in HD-011 and D-213). The draft-review deal and the sent-back case are now handled correctly (below).
- **M6** a draft cancelled before it was sent showed "Memo sent": fixed. Sent means a sent date, or a stage only a sent memo reaches.
- **M7** the objective and the action disagreed: fixed. Work sent back counts as not submitted, and an agreed deal with a draft review asks for the draft.
- **M8** closed deals ignored the chosen campaign: fixed, with a browser test.
- **M9** the open value counted a brand's unsent drafts, and "Need you" did not add up to the pipeline: fixed. The value uses the shared `isOpenDeal` rule; a brand's drafts are their own pipeline stage, so the "yours" badges add up to "Need you". There is a unit test for each.
- **M10** the due date was hidden on phones: fixed. It follows the status at 360 px, with a browser test.
- **M11** the lime "your move" pill was 3.3:1 in the dark theme: fixed. It is solid lime with its own ink colour in both themes.
- **M12** pressing a stage faded the other stages' words to 2:1: fixed. Only the bars fade now, with a browser test.
- **M13** 10 of 13 mutations survived: fixed. 19 mutations now, all caught. The page's own rules (grouping, order, figures, pipeline, campaigns) moved into `lib/deal-list.ts` with unit tests.
- **L14** the whole row was one button named by everything in it: fixed. A first fix (a short label) broke WCAG 2.5.3, which the accessibility scan caught. The row now has a button holding exactly the name and campaign it shows, stretched over the row; the progress, move, date and fee are its description.
- **L15** missing names read "With " and "Waiting on undefined": fixed, with fallbacks. The no-names case is in the catalogue.
- **L16** the order was unstable and Finished was not sorted: fixed. Order is nearest date, then newest, then id; Finished is newest first.
- **L17** the row shows five stages and the drawer six checkpoints: **answered, kept.** The row is the deal's place on the pipeline; the drawer is the finer mission. The screen reader hears "steps" for one and "checkpoints" for the other.
- **L18** payments read only the first 100: **answered, not fixed.** This is pilot scale; beyond 100 payments a row's date shows "—", never a wrong date. Follow-up: page through them, or ask Adhi for the payment's due date on the memo list.
- **L19** countdowns use the device clock: **answered, not fixed in this change.** Every screen does this today. Follow-up: payment rows use the API's `days_overdue`, and work dates use a server date.
- **L20** dead code: removed. That covers the old board helpers and their tests, `notSent`, the fold style, 23 unused words, and the stale comment.
- **L21** a cast around the message-key check: replaced with typed tables.
- **L22** the preview build folder was not ignored: now ignored, and the generated tsconfig change is not committed.
- **L23** duplicate labels: removed. The summary is named by its "Pipeline" heading, and the campaign wrapper is plain. The Deals/Payments switch stays a toggle group (its label does not call it tabs).
- **L24** a comment disagreed with the code: fixed.
- **L25** "₹0" for barter-only, and a filter message with no filter: fixed. It now says "Barter only" and "No open deals right now.", with unit tests.
- **L26** the payment stage allowed "paid": fixed (its ceiling is approval). The stand-in's tidy-up is done. The approved proof on a deal still in progress is kept on purpose and explained in the stand-in.
- **L27** the components were missing from the catalogue: added. That covers the pipeline, rows in every state (including no names), three missions, and the right-hand drawer.
- **L28** the drawer re-read the memo the list already had: fixed (seeded from the list). The drawer now makes 3 calls: payment, proof, record.
- **Nit** fixed ids: now unique per instance.
