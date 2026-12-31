# The workflow: the order we work in, from 12 December 2026

**Status: approved by both founders (D-232, 19 December 2026, and its addendum of 23 December 2026; Erode Harish's yes relayed by Adhi).** Adhi asked for this on 12 December 2026. The order of work belongs to both founders (CLAUDE.md section 0b rule 2). It does not replace the A → B → C order of CLAUDE.md section 0b. It lines up the next stretch of that order step by step, with the temple and the landing page given their place.

Target windows come from `docs/PLAN_TO_WIN.md` section 5 (D-232). They are targets, not promises. Each step ends when its exit test holds, not on a date.

---

## Every session, whatever the step

1. **Read `main`'s CI first.** A red `main` is fixed before anything else (CLAUDE.md section 6).
2. **Two jobs at a time.** The step below names them: job 1 is the most urgent, job 2 is the longest lead time.
3. **Also, per CLAUDE.md section 0b:** one capability audit moved (C16 next; C14 was done on 7 December 2026, D-217), with every document it touches raised and marked in `docs/DOCS_STATUS.md`; and one build outside the product (item 148 done on 31 December 2026, D-262).
4. **Everything to the standard before it lands:** the eight steps of CLAUDE.md section 6, the independent review, the checks of section 0a for anything in `frontend/`. No work-in-progress commits.
5. **Report the numbers** and say which step we are on.

---

## Step 1. Finish what is in flight (now)

| Job | What | Done when |
|---|---|---|
| 1 | **CO6** (D-229, the request-body time limit): the tests rewritten on a virtual clock, the review's findings fixed, the 0a checks, landed | On `main`, CI green |
| 1 | **The widen** (D-228, `b3df52e`): CI read on `main`, the mutation rerun's result read | CI green, survivors none or answered |
| 2 | **B1 and B2 started early** (step 2's job 2): A4, the last part of step A, landed on 7 December 2026 (`ada4efc`, D-218), and the "On its way" figure is only on pull request #149's branch, so it goes with C-ii | B1 drafted for both founders; the interview kit ready |
| Founders | Harish's yes on D-224, on this workflow, and on `PLAN_TO_WIN.md`, the outsider review, `RISK_REGISTER.md`, `research/INTERVIEW_QUESTIONS.md` | Done: D-224 (13 December 2026) and D-232 (19 December 2026), each relayed by Adhi |

## Step 2. The killer faults (job 1), the foundations started (job 2)

**Job 1, the killers**, in this order (Adhi, 11 December 2026): **CO5, DM1, AU1, PP2, PP3, PP1, DM7, DM22.** Each one is re-checked in the code first, proposed, approved, built, reviewed and landed before the next.

**Job 2, the work that takes longest to arrive:**
- **B1:** the product on one page (a press release with its questions and answers): `docs/PRODUCT_ONE_PAGE.md`, approved by both founders (D-232, 19 December 2026).
- **B2 begins:** the interview kit is finished, and the founders start reaching creators and brands. Booking people takes weeks.

**Founders, beside it** (`PLAN_TO_WIN.md` section 1): incorporation filed; MSG91, Meta verification and DLT started; a CA and a lawyer found. Each of these takes weeks and blocks the pilot.

**Target:** by the end of December (`PLAN_TO_WIN.md` stage 0): the killers landed, the company filing submitted, the first 5 interviews done.

## Step 3. The temple and the landing page (job 2), the serious faults (job 1)

**Starts when** the last killer lands, or when the five-second tests are four weeks away, **whichever comes first.** If the killers run late, the temple starts anyway: the test date does not move.

**Job 1:** S2 (the AI pool; proposed, no decision recorded yet), then the outsider review's serious faults by rank.

**Job 2, the landing page, one pass per session.** Each pass is held to the render bar (`docs/standards/frontend.md` section 8b: crops magnified three times, the light's recipe, matched to a reference photograph by measurement) and judged by Adhi before its frames replace the live ones:

| Pass | What it fixes |
|---|---|
| T1 | **Light, stone, shape:** the tower lit evenly from base to crown (rule 12); granite with real grain, not cream plaster; the octagonal dome from Pichard's survey (rule 8), not a ridged gopuram top |
| T2 | **The carving:** pilasters, niches and mouldings cut from the stone at the real density (rules 10 and 11) |
| T3 | **A world at a real hour** (rule 7): each lamp a little different and glowing through haze, the cloister's real bays, palms, people, a near, a middle and a far plane |
| T4 | **The hero turn re-rendered** from the new model, measured on a budget Android phone (risk G6), with a still for weak phones and for reduced motion |
| T5 | **The thalaiyatti bommai** (the nodding doll) in 3D on the landing page |
| T6 | **The sections below the hero:** each with its Tamil root and its signature moment, each judged better than its named reference |

Nothing goes live on the landing page until Harish says yes (CLAUDE.md section 0b rule 2). The renders and studies can be made before then.

**Ends when** the landing page is good enough to put in front of people in the five-second tests.

## Step 4. Evidence (B2 to B4), with B6 and B7 alongside

- **B2 finished:** the interviews done; the five-second tests run on the landing page and the look directions (10 brand owners and 10 creators each, `docs/standards/ux.md` section 2); the findings ranked by evidence.
- **B6 and B7, while the interviews run:** `testing.md` and `frontend.md` raised to the bar; the eight frontend CI checks; the four open stack decisions; a threat model; performance on a real budget Android phone; the roadmap and the register of risks kept current.
- **The Tamil roots research pass:** every root in `docs/research/TAMIL_DESIGN_ROOTS.md` (kolam, the nodding doll, Chettinad tiles, Thanjavur gold, Chola bronze, silk borders, the Sangam landscapes) gets dated primary sources, what is kept and what is dropped, and the exact visual detail; new roots proposed. This feeds B5.
- **B3:** one number for the business, and the HEART measures for each core journey.
- **B4:** one requirements document per core journey.

**Target:** January (`PLAN_TO_WIN.md` stage 1): every interview summarised, the safety builds S1, S2, S4, S7 and S8 live and tested, the site deployed at a real domain with sign-in working.

## Step 5. The look chosen, and going to market (B5, B8)

- **B5:** the look and the brand chosen by both founders from coded prototypes tested with people; every component in every state; each journey's flow.
- **B8:** positioning, the pilot plan, and the pricing tested in the interviews.

**Target:** the pilot in February (`PLAN_TO_WIN.md` stage 2): one niche in Coimbatore, 10 brands paid.

## Step 6. Rebuild and build to the standards (C)

- **C-i:** the capability audits not yet done (C16 and C17 first; C14 done, D-217), rebuilding what falls short.
- **C-ii:** the work on pull request #149 rebuilt to the standards, what depends on the look last.
- **C-iii:** new product features in the order B's evidence ranks them (item 73, the pitch helper, next); the frontend one journey at a time, end to end.

---

## Where we are

Updated in the commit that closes each part.

- **Step 1 done (13 December 2026).** D-226 to D-229 are on `main`; CO6 landed as `659a1e0` (D-229), CI green. Step A was closed on 7 December 2026 (A4, D-218). The widen (D-228) is closed: CI green, mutation rerun 0 survivors. D-224 landed on 13 December 2026.
- **Step 2 under way.** Job 1, the killers: CO5 landed on 19 December 2026 (D-231) and DM1 after it (D-235); AU1 is next, then PP2, PP3, PP1, DM7 and DM22. Job 2: B1 (`docs/PRODUCT_ONE_PAGE.md`) and B2's kit (`docs/research/INTERVIEW_QUESTIONS.md`, `docs/research/INTERVIEW_OUTREACH.md`) were approved by both founders on 19 December 2026 (D-232), with this workflow, the plan, the risk register and the outsider review. **B1 is done.** B2 is under way: the founders book the 12 brands and 12 creators.
