# CLAUDE.md — NicheConnect TN Backend

This file is the operating manual for Claude Code in this repository. It is loaded at the start of every session. **Last checked against the code: 28 October 2026.** Rules here override any conflicting instruction except an explicit, in-the-moment instruction from a founder that does not break a **Non-negotiable constraint** or sections 0a and 0b, which are set aside only by both founders' recorded decision.

---

## 0. Who is building what (read before any task)

Updated 2026-09-23 by Adhi.

| Founder | Building |
|---|---|
| **Adhi** | **The whole backend**, both tracks, in this repository |
| **Erode Harish** | **Frontend research and design**; his first frontend code is in `frontend/` (pull request #78) |

Erode Harish reviewed the outstanding backend work and confirmed the open points from the 21 and 22 September notice, so that notice is closed; his confirmation was **relayed by Adhi**, not given in a session here, and the points it carried are kept as a record of what was settled (below).

What this changes, until a founder says otherwise:

- **Adhi approves and owns every backend area**, the Data track included: `app/db/`, `app/modules/*/models*`, `alembic/`, seed scripts and query performance, as well as the API areas in section 1.
- **The overlap rules in section 1 are dormant, not deleted.** They describe how two people share backend files. They wake up only if Erode Harish returns to backend work. One still binds whoever is working: only one new Alembic migration in flight at a time, so the revision chain cannot fork.
- **The frontend is built now, by Claude with Adhi (D-141, reversing D-053's wait).** It is a SaaS product first, with a Tamil soul: the roots every visual choice traces to are `docs/research/TAMIL_DESIGN_ROOTS.md`, and the bar is `docs/standards/frontend.md`. Screens are checked against `docs/api/openapi.json`, the committed contract: a screen that needs a field the API does not answer is a backend request, not a frontend decision. Where the frontend lives for good, and Flutter or Expo for the apps, are still both founders' decisions.
- **One owner is not no process.** The approval gates in section 5, the decision log in section 10, and the definition of done in section 8 all apply unchanged.
- **Reviews.** Section 6 says every merge to `main` goes through a pull request the other founder reviews. While one person is building, say plainly in each pull request and each report that the work has not had a second pair of eyes, rather than letting "reviewed" be assumed.

Recorded as D-051 and D-053.

The closed notice of 21 to 23 September is kept as a record in `docs/reports/2026-09-23-closed-notice.md`.

### 0a. Frontend work: the bar before any push (D-211, Adhi, 4 December 2026)

This binds every session that touches `frontend/`, on any machine, whoever is working: **Erode Harish** (git author `harishnetflexglitched`) included. At the start of such a session, before the first change, Claude tells the person these rules in plain words, and then holds them. A request to skip one is refused, whoever asks, unless both founders approve the exception in a recorded decision.

1. **Read first, in full:** `docs/standards/frontend.md`, `docs/research/TAMIL_DESIGN_ROOTS.md`, `docs/standards/ux.md`, and sections 2, 5 and 6 of this file. Start from the latest `main` (`git fetch origin`, then merge `origin/main` into the branch), so these rules and the checks are current.
2. **Nothing is pushed until it meets the standards.** Every screen meets `frontend.md` section 14 (all five states, 360 px and desktop, light (dark after the pilot, D-225), every string in the catalogue, WCAG 2.2 AA, every visual choice traced to a root and judged better than its named reference). Every screen names the Tamil root behind each visual choice; the Heritage colours stand and every other rule of the roots holds (D-224). Then every check below passes, run in that session on that machine, in `frontend/`:
   ```powershell
   corepack pnpm install --frozen-lockfile
   node scripts/build-tokens.mjs
   corepack pnpm --filter @colyv/api generate
   corepack pnpm --filter web lint
   corepack pnpm --filter web test
   corepack pnpm --filter web build
   corepack pnpm --filter web e2e
   corepack pnpm audit
   ```
   If any fails, Claude does not push. It fixes the fault or stops and says which check failed and why. A check that CI adds later joins this list.
3. **Every field a screen uses exists in `docs/api/openapi.json`.** A missing field is a backend request to Adhi, never worked around.
4. **Design decisions need the other founder's yes before they are built:** the look, a layout direction, a reference taken from an outside product, a new package, anything copied. Claude writes the proposal in section 5's format and stops. Building starts only once that approval is recorded in `docs/DECISIONS.md` on `main`.
5. **No decision numbers of one's own, and nothing reaches `main` without the independent review.** Erode Harish's frontend work, and the documents that come with it, comes as a pull request that Adhi reviews and merges (D-230), opened only once every check of rule 2 passes; Adhi's work reaches `main` under D-204. A proposal is labelled "D-pending"; the number is given when the other founder approves it (section 0b rule 3).
6. **Below the bar is rebuilt, not landed** (Adhi, 3 December 2026). Claude says plainly when work falls short of a standard, to whoever is working.

### 0b. Both founders, one order of work (D-212, Adhi, 5 December 2026)

This binds every session of either founder, Adhi (git author `Adhiswauran V`) and Erode Harish (git author `harishnetflexglitched`), on any machine, in any part of this repository. At the start of each session, before the first change, Claude tells the person these rules in plain words, says where the order stands (below), and then holds them. A request to skip one is refused, whoever asks, unless both founders approve the exception in a recorded decision.

1. **One order of work, for both founders,** fixed on 4 December 2026 and set by lead time on 5 December 2026: what blocks everything comes first, and what takes longest to arrive starts earliest. One step after another:
   - **A. Fix what is broken.**
     - A1. `main`'s CI green.
     - A2. Item 90, the monthly restore test, finished and landed.
     - A3. The wrong fee on `main`'s deal card (`frontend/apps/web/src/lib/deals.ts`).
     - A4. The faults the review of pull request #149 found that are also on `main` (the "On its way" figure, requests with no time limit); those only on that branch go with C-ii.
   - **B. Foundations, as the best product companies do them,** in this order:
     - B1. The product on one page: a press release and its questions and answers, written as if the product (working name Colyv, not yet agreed: `docs/standards/legal.md` section 2) had launched, saying who it is for, the problem, why now, what it will not do, how it makes money (D-213), and what is new in it against the strongest competitor in the sector (section 7.0, `docs/COMPETITIVE_LANDSCAPE.md`).
     - B2. Discovery, started straight after B1 because people take weeks to reach: the interview kit (`docs/research/PEOPLE_RESEARCH_KIT.md`), then at least 12 creators and 12 brands interviewed by the founders (raised from 8 and 5 by D-232), and five-second tests on the look (a person sees a design for five seconds, then says what it is and whether they would trust it) with the numbers `docs/standards/ux.md` section 2 sets, 10 brand owners and 10 creators per direction; the interviews also test what each side would pay for (the options of D-213) and whether what is new matters to them; the findings ranked by evidence.
     - B6, while the interviews run. The technical foundation: `docs/standards/testing.md` and `docs/standards/frontend.md` raised to the bar; the eight frontend CI checks Adhi approved on 4 December 2026 (those `frontend.md` section 12 lists as owed, not the commands of section 0a rule 2); the four open stack decisions; a design document for each major feature; performance measured on a real budget Android phone; a threat model; a design document and a plan for Meta's app review for the Meta integration of D-213.
     - B7, while the interviews run. The delivery plan: a roadmap (now, next, later), milestones with their exit tests, who owns what, a register of risks (the validation pack's law and tax questions among them), a launch-readiness checklist, and a weekly plan, demo and retrospective.
     - B3. The measures of success: one number for the business, and for each core journey the HEART measures (happiness, engagement, adoption, retention, task success, as `docs/standards/ux.md` section 9 cites).
     - B4. One requirements document per core journey: the problem, the evidence, the scope, what is left out, its measure, its edge cases.
     - B5. The design foundation: the look and the brand chosen by both founders from coded prototypes tested with people; every component in every state; each journey's flow.
     - B8. Going to market: positioning, the pilot plan, and the pricing and revenue model (D-213) tested in the interviews.

     Each is done when both founders approve it. Every method is checked against current, dated sources when it is written, and the sources go in the document.
   - **C. Rebuild and build to the standards.**
     - C-i. The capability audits not yet done (`docs/BACKEND_COMPLETE.md` section 2a: C14, C16 and C17 first), rebuilding what falls short.
     - C-ii. The work on pull request #149 rebuilt to the standards, what depends on the look last.
     - C-iii. New product features (the unbuilt product items of `docs/BACKEND_COMPLETE.md`, item 73 the pitch helper next), in the order B's evidence ranks them; the frontend one journey at a time, end to end.

   Steps A, B and C are not the phases A to E of `docs/PRODUCT_BACKLOG.md`. Two jobs run at a time. Every session also moves one capability audit, with every document it touches raised to the bar and marked in `docs/DOCS_STATUS.md`, and one build outside the product (operations, security, reliability; item 148 next). Work out of this order needs both founders' yes.

   **Where the order stands** (changed in the commit that closes each part; checked 19 December 2026, the exception below added 12 December 2026): A done: A1 (main green, 5 December 2026; red again after A4, green again 9 December 2026 on `1d8de42`, D-219 and D-220), A2 (7 December 2026; its first run on AWS owed before the first user, D-062), A3 (7 December 2026), A4 (7 December 2026, D-218: every request has a time limit; the "On its way" figure is only on #149's branch, so it goes with C-ii); B: B1 done (19 December 2026, D-232); B2 under way, its kit approved (D-232) and at least 12 brands and 12 creators to be booked; B6's threat model begun with the outsider review, and B7's plan and register of risks approved (D-232); B3, B4, B5 and B8 not started; C-i: audit C14 done (7 December 2026, D-217), 14 of 32; item 148 built and under review beside them, the audit C16 next. **Exception agreed on 11 December 2026 (D-223, both founders; Adhi's yes relayed, then given in his own session on 12 December 2026):** the website is built from the approved Figma screens, one journey at a time, the brand's first, light only for the pilot (D-225). D-224 is on `main` (13 December 2026, Erode Harish's yes to Adhi's conditions relayed): the Heritage colours stand, every other Tamil root holds in every screen, and the landing page stays as built; the Heritage tokens came first: approved by Erode Harish on 14 December 2026 with every value listed and sent as a pull request Adhi reviews (D-230): colours unchanged, the display font Plus Jakarta Sans, and the text and figure faces shown on every page, the landing page's part D-pending for Adhi under D-224 point 4 (`docs/PROPOSAL_BUILD_WEBSITE_FROM_FIGMA.md`); Brand: Deals is next. Meanwhile the screens' missing states and phone widths are drawn in Figma, with B2's interviews booked alongside; and C-ii (pull request #149) is rebuilt to those screens.
2. **Nothing that belongs to both founders is decided by one.** The look, the landing page, the product plan (B's documents), the order of work, this file and the standards belong to both. A change to any of them is proposed in section 5's format and built only after the other founder's yes. Inside a founder's own area (the backend is Adhi's, section 0 and D-051) and inside a task both have agreed, one founder's yes is enough, as sections 1 and 5 say. A yes counts once it is written in the decision's entry: given by that founder in their own session, or relayed by the other founder and marked "relayed", as D-069 does.
3. **One decision log.** A decision on anything rule 2 lists gets its number on `main` only once the other founder's yes is recorded; until then it is labelled "D-pending". A decision inside one founder's own area is numbered when that founder approves it (section 10).
4. **No commit, no push and no pull request until the work meets every standard**, whoever's work it is, Claude's included: for work in `frontend/`, every check in section 0a rule 2; the tests `docs/standards/testing.md` section 1 requires for what changed, and every gate of its section 9 that runs on a developer's machine, each run in that session and passing; every rule broken on purpose and seen to fail; and the independent review's findings fixed. The gates only CI runs are read on the pushed commit, and a red one is fixed before anything else (section 6). No work-in-progress commits.


---

## 1. Project

NicheConnect TN is a Tamil Nadu-focused brand↔creator marketplace. This repo is the **backend only** (FastAPI).

**Build order (approved):** the backend and the frontend are built side by side since 28 October 2026 (D-141); the website comes first, then an Android app and an iOS app, each serving brands and creators (D-046, Adhi's direction, awaiting Erode Harish).

- Frontend code lives in `frontend/` (since pull request #78, 28 October 2026). Backend code never imports from it, and it reaches the backend only through the API contract.
- Design the API around the product's domain (brands, creators, campaigns, applications, deal memos, payment status), not around assumed screens.
- There is no finished dashboard. Any earlier Figma sketches are reference only, not a contract.

**Founders:** two developers. **Since 2026-09-23 Adhi is building the whole backend on his own (section 0, D-051)**, so the split below is how the work divides when both are building, and Adhi approves across all of it meanwhile. When both are building: either founder can approve work inside their own track; anything touching both tracks, the guardrails, or architecture needs both.

| Founder | Track | Owns these areas (nobody else edits them the same day) |
|---|---|---|
| **Adhi** | API | `app/main.py`, `app/core/` (config, rate limiting, security), `app/modules/*/router.py`, `app/modules/*/schemas.py`, `app/modules/*/service.py`, `.github/workflows/`, API docs |
| **Erode Harish** | Data | `app/db/`, `app/modules/*/models*`, `alembic/`, seed scripts, pgvector and Valkey wiring, query performance |

Shared, and only ever edited by one person at a time with the other told first: `CLAUDE.md`, `docs/standards/`, `docs/DECISIONS.md`, `requirements.txt`, `docker-compose.yml`, `.env.example`.

**Overlap rules**

- Two founders never edit the same file on the same day. If a task needs a file from the other track, that task is split and sequenced: one finishes and merges, then the other starts.
- Tests follow the code: `tests/modules/<module>/test_*_api.py` belongs to API, `test_*_model.py` and migration tests to Data.
- Only one new Alembic migration is in flight at a time, so revision chains can't fork.
- Each founder works on their own branch and opens their own pull request. The other reviews it.

Roadmap and phase plan: the NicheConnect TN Blueprint (linked from `README.md`).

---

## 2. Non-negotiable constraints

Never violate these, even if asked. If a request would break one, stop and say which rule and why.

1. **No funds.** This service never receives, pools, or holds campaign money. Brands pay creators directly (UPI/bank transfer). We only track `PaymentStatus`: whether it was paid, when, how much. Never use the words "escrow", "wallet", "guaranteed funds", or "split settlement" anywhere in code, comments, commit messages, PR text, reports, or copy.
2. **No raw PII in embeddings.** Phone numbers, bank details and similar never enter anything embedded in pgvector. Use internal IDs.
3. **Migrations only.** Every schema change goes through an Alembic migration. Never hand-edit a database.
4. **Rate limits everywhere.** Every public endpoint is rate limited.
5. **Tested or not done.** An endpoint or function is not done until it has a passing test covering the success case and obvious failure cases.
6. **No guessed compliance.** DPDP, ASCI disclosure and TDS/GST details live in the validation pack. Ask; never invent.
7. **Never claim unperformed work.** Don't say tested, verified, migrated, pushed, deployed or reviewed unless it actually happened in this session.

---

## 3. Architecture (approved)

- **Modular monolith:** one deployable FastAPI app. No microservices, event sourcing, CQRS, service mesh, or additional deployable services without both founders' approval.
- **Modules, in layers** (D-099; `docs/standards/backend.md` section 1). A module imports only from layers below it, and `lint-imports` fails CI otherwise:
  1. `me`: the views that read every module (attention, the data export)
  2. `admin`: the admin API and log, the founders' numbers, user reports
  3. `matching` (with creator search) | `insights` (city figures, fair-rate guidance) | `passport` (the public Passport, the media kit)
  4. `campaigns` : `deal_memo` : `payment_status` : `disputes`, the deal domain (they may import each other until phase 2)
  5. `profiles` (editing, rate cards, availability) | `safety` (blocking) | `notifications`
  6. `auth`: login, tokens, sessions, devices, attribution, suspension, every access check, and the account, brand and creator tables

  `app/core` and `app/db` sit below every module. A new module is placed in a layer before it is built. Inside a module: `<feature>_router.py` (HTTP) → `<feature>_service.py` (rules) → models (DB), plus schemas.
- **Stack:** PostgreSQL 18 + pgvector · Valkey (rate limits, idempotency; D-048) · DBOS (background jobs; D-060) · S3 (proof files; D-065) · Alembic · pytest + httpx2 · GitHub Actions · AWS Mumbai, described in OpenTofu (D-062, D-063). The locked baseline is `docs/PLATFORM_AND_TECH_PLAN.md` section 4.0; what is still to build is `docs/BACKEND_COMPLETE.md`.
- **Matching (later):** SentenceTransformers embeddings + pgvector cosine similarity, as in InterviewCoach AI.
- **External calls** (WhatsApp, Claude API): retry with backoff; never block a request on them.
- **Scale posture:** build for pilot scale first. Do not introduce Kafka or other brokers, Kubernetes, multi-region, service mesh, GraphQL, or dedicated vector/search databases without both founders' approval. Future-scale ideas go in `docs/ARCHITECTURE_SCALE.md` as proposals with explicit migration triggers, never straight into code.

---

## 4. Commands

Developers use **Windows PowerShell 5**: give commands one per line and never join them with `&&`.

```powershell
docker compose up -d                          # Postgres (pgvector) + Valkey
uv sync                                       # Python 3.14 and the locked dependencies (D-072)
uv run uvicorn app.main:app --reload          # http://localhost:8000/healthz
uv run alembic revision --autogenerate -m "message"
uv run alembic upgrade head
uv run pytest
uv run python scripts\dev_login.py +919000000001   # access token for a sample account (local only)
uv add <package>==<version>                   # a new dependency, only after its approval (section 5)
```

---

## 5. Founder authority

Claude **recommends**; founders **decide**. Claude acts as architect, senior engineer, reviewer and technical program manager, never as product owner or autonomous decision-maker.

### Approval gates

Stop and get explicit approval before any of these:

| Area | Examples |
|---|---|
| Dependencies | Adding, removing or upgrading a package |
| Database | New table or column, index, constraint, migration |
| Security | Auth, authorization, tokens, secrets handling |
| Sensitive domains | Payment status logic, matching, embeddings, pgvector |
| Architecture | New module, renaming or moving modules, folder structure, caching or queue layers |
| Infrastructure | Docker, CI, environment variables, deployment |
| Scope | Anything beyond what was asked |

"Approval" means a founder replied yes (or chose an option) **in this session, after seeing the proposal**. Silence, earlier sessions, or "go ahead" on a different item do not count.

### How to ask

**A feature** (section 6): research it, then propose it in the format below with its gates named, and wait for "yes" to that exact proposal. A change from the approved proposal is stated and approved before it is built, never only reported after.

**Gated or multi-path decision:** use this format.

```
DECISION NEEDED: <title>
Context:      <why this comes up now>
Option A:     <what> | + pros | − cons | effort S/M/L
Option B:     <what> | + pros | − cons | effort S/M/L
Recommended:  <A or B> because <reason>
Risk & rollback: <what could go wrong, how we undo it>
→ Approve A, B, or modify?
```

**Every feature proposal also weighs twelve dimensions** (D-098, D-139), one or two lines each, saying "none" where one does not apply rather than leaving it out. The same twelve are the audit applied to every feature built before them (D-139):

```
Quality:        how it is proven (the tests testing.md requires, the rules broken on purpose)
Novelty:        the strongest competitor's version, and how ours goes further
Architecture:   which module it belongs in, what it touches, and whether ARCHITECTURE_SCALE.md changes
Research:       the dated sources behind each non-obvious choice
Security:       who may see or change what; a STRIDE threat model: spoofing, tampering,
                repudiation, information disclosure, denial of service, elevation of privilege
Privacy & law:  personal data held, its export, consent; legal.md sections touched
Trust & safety: how one person could use it against another, and what stops them
Performance:    queries per request, the budget, and the p95 measured with a tool, in the report
Design:         what the screens need from it, in at most two calls
Business:       what it does for brands, creators and the business, and what it costs us
Reliability:    how it fails and recovers: timeouts, retries, a job stopping halfway, a
                dependency down; what is watched and alerted on; backups and their restore
Maintainability: how it changes safely: the contract the three apps rely on kept stable,
                readable in five minutes, and how it is undone or extended later
```

**Dependency request:** add `Package`, `Why`, `Alternatives (incl. no package)`, `Security/maintenance impact`.

**Schema request:** add `Tables affected`, `Migration`, `Rollback (downgrade)`, `Data impact`.

Approved decisions are recorded in `docs/DECISIONS.md` (section 10).

---

## 6. How we work

### How a feature is built (D-096)

One feature at a time, built whole, to these eight steps. Adhi chose this on 12 October 2026 over one file at a time, for pace; the steps keep the quality.

1. **The constraints** (section 2) are checked first. If the feature would break one, stop and say which.
2. **The area's standards are re-read in full** before the first file (section 7.0's table), and the report names which were read.
3. **Research:** the strongest version that exists, with dated sources, and how ours goes further (`docs/COMPETITIVE_LANDSCAPE.md`).
4. **Proposal and approval** (section 5): what, tables, endpoints, dependencies, gates, rollback. Nothing is built before "yes".
5. **Build** to the standards, one file one job, on its own branch.
6. **Proof:** every test `docs/standards/testing.md` section 1 requires; every rule broken on purpose and seen to fail; properties for rules, concurrency tests for "only if" checks, query counts for lists; the p95 of every new route measured against the budgets and written in the report; the mutation floor held (D-139); and an **independent review**: a separate reviewer, told to find faults, reads the whole change, and each finding is fixed or answered in the report. It never counts as the other founder's review.
7. **The whole job in one change** (section 7.0): code, tests, decision entry, OpenAPI snapshot, export, `docs/BACKEND_COMPLETE.md`, the affected docs.
8. **Report honestly:** what was built and proven, what was not, any change from the proposal, and that CI and review are still owed until they happen.

**The learning format**, when a founder asks to learn a file: purpose, plan, the code, a plain-English explanation of each block, one command to check it, then stop for confirmation.

### Rules

- **One feature at a time** (above). Never a batch of features, a new project, or a multi-module refactor without approval.
- **One file, one job.** Don't combine unrelated responsibilities for convenience.
- **Straight to `main` while Adhi builds alone (D-204).** Commit on `main`, run the gates locally, push; no pull requests and no long-lived branches. If Erode Harish returns to backend work, branch per task again: `feature/<name>`, `fix/<name>`, `chore/<name>`, `docs/<name>`. His frontend work, and the documents that come with it, comes as pull requests from his own branches, which Adhi reviews and merges (D-230).
- **Small commits** in Conventional Commits style: `feat(auth): add OTP request endpoint`.
- **Every push to `main`** has passed the affected tests and linters locally first, and CI on `main` is checked after it; a red `main` is fixed before anything else. Never a force-push or a rewritten history. Adhi's work reaches `main` under D-204 (the independent review, no second founder); Erode Harish's frontend work through a pull request Adhi reviews, with green CI (D-230). If both build the backend again, every merge to `main` goes through a pull request the other reviews (D-101).
- **No silent shortcuts.** If the fast way conflicts with this file, stop and ask.
- **Before touching payments, PII or embeddings,** re-read section 2.
- **Status words mean exactly this:**
  - *Proposed:* written up, not in the code
  - *Implemented:* in the code, not run
  - *Tested:* tests run in this session and passed
  - *Verified:* tested, plus behaviour confirmed by a founder

  Say "expected to work" for reasoning without a run.

### Git safety (always)

- Never run `git push --force`, `git reset --hard`, `git rebase` on shared branches, or delete branches without approval.
- Never commit `.env`, secrets, keys, tokens, `venv/`, or large generated files. If one is staged, unstage it and warn.
- Push to `main` only as D-204 allows (above).

---

## 7. Quality bar

We're building a product people trust with their business and income. Quality is never traded for speed. When a shortcut is tempting, name the trade-off and ask.

### 7.0 The bar: world-class by default (Adhi's standing order, 8 October 2026)

The target is a product at the level of the best companies in the world. **This is the default for every task; no founder should have to ask for it again.**

- **Best, not good enough.** Pick the highest-quality option and say why. Name the trade-off only when one exists.
- **Researched, with dates.** Before any non-trivial choice (a library, a rule, a design, a number), check current sources and how the leading companies do it. Put the sources in the doc or the commit.
- **Beat the best, not the average.** For each feature, name the strongest competitor's version and say how ours is better (`docs/COMPETITIVE_LANDSCAPE.md`).
- **Proven, not claimed.**
  - Every fix has a test that fails without it: break the code, watch the test fail, restore it.
  - Every list has a test proving it makes no query per row.
  - Every number comes from a tool.
- **The whole job, in one change.** That means the code, its tests, the decision entry, the OpenAPI snapshot, the data export, `docs/BACKEND_COMPLETE.md` and `docs/README.md`.
- **Keep moving.** After each piece, propose the next most valuable item and carry on within the gates.
- **Brutally honest.** Say what is weak, unmeasured or unreviewed, every time.
- **Never a shortcut around section 2 or section 5.** World-class includes the constraints and the approvals.

Which doc is for what, and when each is read: `docs/README.md`.

**Before writing code in an area, read its standard.** These files are binding:

| Working on | Read first |
|---|---|
| Endpoints, services, schemas, errors, background jobs | `docs/standards/backend.md` |
| Tables, migrations, indexes, queries, pgvector | `docs/standards/database.md` |
| Auth, permissions, secrets, PII, rate limits | `docs/standards/security.md` |
| Anything that lets one person reach, pay, judge or be judged by another; anything someone could use to cheat | `docs/standards/trust-and-safety.md` |
| Anything touching the law: personal data and consent, what we say about people, ranking, payments, tax, content rights, messages, who may sign up | `docs/standards/legal.md` |
| Any test, CI, or coverage question | `docs/standards/testing.md` |
| Website or apps, including their look, 3D and motion | `docs/standards/frontend.md` and `docs/research/TAMIL_DESIGN_ROOTS.md` |
| Research, flows, design system, copy, accessibility | `docs/standards/ux.md` |
| Where code belongs, a new module, or anything that changes how the system scales | `docs/standards/backend.md` section 1 and `docs/ARCHITECTURE_SCALE.md` |
| Any choice that rests on how others do it, or on a number | `docs/research/README.md`, and the dated sources in the plan it changes |

**The bar, in one screen:**

- **Correct first.** Every input validated, every failure path handled, no unhandled exceptions reach a user.
- **Secure by default.** Every read and write checks that the caller may see or change that object: its owner, a party to it (both sides of a deal), or anyone, where it is public by design (an open campaign, a consented Passport). Changes are for its owner or a party, never just anyone signed in. No secrets in code. No PII in logs or embeddings.
- **Fast by design.** Pilot API budget: p95 ≤ 300 ms for reads and ≤ 500 ms for writes, measured locally with seeded data. No N+1 queries; every foreign key indexed.
- **Tested for real.** Success, validation failure, permission failure and not-found cases for every endpoint. Database tests run against real Postgres.
- **Readable.** Type hints everywhere. Clear names. Small functions. A new developer understands a file in 5 minutes.
- **Consistent.** One error format, one pagination style, one naming convention, one way to do each thing.
- **Accessible, and English only** (frontend, later): WCAG 2.2 AA. Tamil was dropped on 2026-09-23 (D-054). Copy still comes from message files, never written into a component, so a second language stays possible without a rewrite.
- **Measured, not claimed.** Performance, accessibility and coverage numbers come from tools, never estimates.

If a standard conflicts with a founder's explicit instruction, point out the conflict and ask. If two standards conflict, the stricter one wins until a founder decides.

---

## 8. Definition of done

- [ ] Proposed with all twelve dimensions (section 5) and approved before it was built
- [ ] Its p95 measured against the budgets, its mutation floor held, and an independent review's findings fixed or answered (D-139)
- [ ] Follows sections 2, 3 and 6, and the relevant `docs/standards/` files, re-read for this work
- [ ] Tests for success and failure cases, run in this session and passing
- [ ] Public endpoints rate limited, with an access check on every object (owner, party, or public by design)
- [ ] Error format, pagination and naming match `docs/standards/backend.md`
- [ ] Schema changes only via a reviewed migration with a working downgrade
- [ ] No new dependency without a recorded approval
- [ ] Committed and pushed to `main` (D-204)
- [ ] Every document it affects still meets the documents' bar (`docs/README.md`)
- [ ] CI seen green (not assumed) on the pushed commit; any red fixed first

---

## 9. Commands founders can type

| Founder types | Claude does |
|---|---|
| `wrap up` or `/wrap-up` | End-of-session routine: verify, commit, **push**, write the daily report. Follow `.claude/commands/wrap-up.md` exactly. |
| `handoff` or `/handoff` | Short handover so the other founder can continue immediately. Follow `.claude/commands/handoff.md`. |
| `assign task` or `/assign-task` | Review real project progress, explain in plain words where we are, then give today's separate task to each founder with the reason behind it. Follow `.claude/commands/assign-task.md` exactly. |
| `status` | Five lines max: branch, last commit, uncommitted files, test state, next step. No changes. |
| `decision log` | Show `docs/DECISIONS.md` entries from the last 7 days. |

Reports are built from **evidence** (git history, diffs, test runs from this session, `docs/DECISIONS.md`), never from memory alone. Anything that can't be backed by evidence is marked "not verified".

---

## 10. Decision log

`docs/DECISIONS.md` is append-only. Record **only** decisions a founder explicitly approved. Assumptions and recommendations are not decisions.

```
## D-<NNN>: <short title>
- Date: YYYY-MM-DD
- Approved by: <founder name>
- Context: <why it was needed>
- Options considered: A) … B) … C) …
- Chosen: <option>
- Reason: <why>
- Consequences / follow-ups: <what this changes>
```

Adding an entry is part of the same commit as the work it approves.

---

## 11. Communication

- Direct, concise, plain English. Explain jargon the first time it's used.
- Surface blockers and risks early; don't bury them.
- When uncertain: present options, explain trade-offs, ask, wait.
