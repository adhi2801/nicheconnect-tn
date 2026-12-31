# The docs, and when each is read

Every file here has one job. If two files start doing the same job, one of them goes. `CLAUDE.md` (at the root) is the only file read at the start of every session; it points here.

## 0. The bar every document meets (D-098, raised by D-139)

Adhi, 12 October 2026: every md file at the level of the best. A document meets the bar when:

1. **Its first lines** say what it is for, who reads it, and when it was last checked against the code.
2. **It is true today:** no stale number, claim or name.
3. **It is sourced:** every non-obvious rule or number cites the published practice or the measurement behind it, with a date.
4. **It weighs the twelve dimensions** (`CLAUDE.md` section 5) that apply to it, and says which do not.
9. **It is at the level of the best published practice, not above our measurements:** each standard names the strongest outside benchmark for its area (for example OWASP ASVS and MASVS, WCAG 2.2, ISO/IEC 25010, Google's SRE practice, AWS Well-Architected), says where we meet it, beat it or fall short, and raises a number only once a tool has shown it can be held (D-139).
5. **It names its own gaps:** what is weak, unmeasured, unreviewed or waiting.
6. **It is actionable:** it points to the items in `BACKEND_COMPLETE.md` and the decisions that act on it.
7. **Each fact lives in one place:** others link to it rather than copy it, so nothing drifts.
8. **It is plain and scannable,** and `tests/test_docs.py` passes: every decision number, path and link in it exists.

Dated reports, the decision log and the papers in `decided/` are records: they keep what was true when written, and get only a status line saying what became of them.

**Progress on the capability audits** (`BACKEND_COMPLETE.md` section 2a): 10 of 32 audited by 8 November, nine gaps found and fixed with tests seen failing first (D-174 to D-176). From 8 November (Adhi: follow every md file, or do not build), every change, and every audit, goes through all eight steps of `CLAUDE.md` section 6 and its report shows the evidence for each; C1 to C10 are re-opened against the eight steps as well as the code.

**Users first** (Adhi, 12 November 2026): direct offers, a creator's deal with a brand not yet on the platform, built switched off (D-189, item 149). Its decision entry carries the first privacy impact assessment under D-188 (`standards/legal.md` section 0); the documents it changed: `standards/security.md` sections 1 and 5, `standards/trust-and-safety.md` section 3.2, `standards/legal.md` sections 3.1 and 4, `standards/database.md` section 6, `BACKEND_COMPLETE.md` (item 149 and row C13), `PERFORMANCE.md` and `COMPETITIVE_LANDSCAPE.md` section 5.

**Progress on the world-bar pass** (Adhi, 6 November 2026: "all md files ... ultimate world class standards ... sky high"): all eight standards gained a section 0, "the benchmarks we beat": each leader's published bar with its dated source, ours against it with a number, what enforces it, and whether it holds today; the twelve dimensions in each; the root `README.md` rewritten for a reader outside the team. Decisions taken in the pass: D-166 to D-172. Found and marked owed on the way: `frontend.md` claimed Lighthouse and axe-core gate CI, which no workflow did then (wiring approved, D-171); both have been decided on 18 November (D-198) and have gated `main` since 20 November 2026 (D-198: the `frontend` job's browser tests and Lighthouse budgets in `.github/workflows/ci.yml`). **On 6 November** the pass went on through the rest (Adhi: every md file, with researched depth): new research on the backend, on earning at scale and on the frontend's code and flows (`research/`); both finish lines rebuilt from it; the map (`ARCHITECTURE_SCALE.md`, `PERFORMANCE.md` measured again, `PLATFORM_AND_TECH_PLAN.md`'s baseline re-checked); strategy (`COMPETITIVE_LANDSCAPE.md` version 5, `BILLION_DOLLAR_GAP.md`, `GO_TO_MARKET.md`, `PSYCHOLOGY_AND_TRUST.md`, `SURVIVAL_PLAYBOOK.md`, `REVENUE_RESEARCH.md`); operations (`INCIDENT_RESPONSE.md`, `../infra/README.md`); `REVIEW_FINDINGS.md`, `API_CONTRACT_FINDINGS.md`; and a status line on every record (`decided/`, `reports/`, `assignments/`, `PRODUCT_BACKLOG.md`, `PLAYBOOK_GAPS.md`). Next: the frontend proposals and design files, `DEAL_RECORD_VERIFY.md` checked against the code, and each research file re-checked. **On 11 November** (Adhi: everything to the world bar): four operations rows in `standards/backend.md` (error budgets with burn-rate alerts, on-call, game days, postmortems) approved as D-185, with `POSTMORTEM_TEMPLATE.md` and `INCIDENT_RESPONSE.md` changed to match and items 145 to 148 owed; three more proposed, not approved: SOC 2 and ISO 27001 readiness (`standards/security.md`), a privacy impact assessment in every proposal touching personal data (`standards/legal.md`), and an outside accessibility audit before launch (`standards/frontend.md`).

**Progress on the D-139 pass** (27 October): every md file raised again to twelve dimensions and point 9, one file at a time, each coming back to Adhi before it binds. Order: the standards (security, backend, database, testing, trust and safety, legal, frontend, ux), then the map, strategy and operations as below. None raised yet.

**Progress on the D-098 pass**, kept as the record. Raised on 12 October: `CLAUDE.md` and this index. On 14 October: `standards/backend.md`, `standards/database.md`, `standards/security.md`, `standards/testing.md`, `standards/trust-and-safety.md`, `standards/ux.md` and `standards/frontend.md`; and in the map, `BACKEND_COMPLETE.md` section 2, `ARCHITECTURE_SCALE.md` and `PERFORMANCE.md` brought up to date. Next, in this order:
1. The last standard: legal.
2. The map: `BACKEND_COMPLETE.md`, `ARCHITECTURE_SCALE.md`, `PLATFORM_AND_TECH_PLAN.md`, `PERFORMANCE.md`.
3. Strategy: the competitive landscape, the billion-dollar gap, trust, go to market, revenue, survival, the backlog.
4. Operations: the root README, `SECURITY.md`, the incident plan, the infra guide, the verify guide, the two findings files, the screen-to-API map, the commands.
5. A status line on each paper in `decided/`.

## 1. Rules: read before working in the area (binding)

| File | Read before |
|---|---|
| `standards/backend.md` | Any endpoint, service, schema, error or background job |
| `standards/database.md` | Any table, migration, index or query |
| `standards/security.md` | Anything touching login, access, secrets, personal data, rate limits or dependencies |
| `standards/trust-and-safety.md` | Anything that lets one person reach, pay, judge or be judged by another, and every way someone could scam another person or us |
| `standards/legal.md` | Anything touching the law: personal data and consent, what we say about people, ranking, payments, tax, content rights, messages, minors, and every Confirm question for the lawyer and CA |
| `standards/testing.md` | Any test, CI change, or claim that something is tested |
| `standards/frontend.md` | Any web or app work (built now, beside the backend: D-141) |
| `standards/ux.md` | Any design, flow or copy, and backend choices that shape them |

## 2. The record: what was decided (append-only)

| File | What it holds |
|---|---|
| `DECISIONS.md` | Every founder decision, numbered. Never edited, only added to. |
| `decided/` | The proposals and papers behind decisions already built, kept as reasoning. Index in `decided/README.md`. |
| `reports/` | Daily engineering reports, as written that day. |

## 3. The plan: what is left (kept current)

| File | What it holds |
|---|---|
| `BACKEND_COMPLETE.md` | **The one list of what the backend still needs**, with each item's gate. When it is empty, the backend is complete. |
| `FRONTEND_COMPLETE.md` | **The one list of what the website and both apps still need**: 341 items in seventeen areas (decisions, identity, design system, components, experience, journeys, screens, landing page, motion, 3D, accessibility, performance, engineering, being found, the apps, what puts us ahead, release), each with its proof and gate, counted from the tables (31 October 2026). |
| `PLATFORM_AND_TECH_PLAN.md` | The locked technology baseline (section 4.0) and the platform plan. |
| `PRODUCT_BACKLOG.md` | The original product phases A to E, kept for `assign-task`'s progress view; open items are carried in `BACKEND_COMPLETE.md`. |
| `DOCS_STATUS.md` | **Which documents meet the bar, file by file**: one row per Markdown file, its kind, status, check date and evidence; `tests/test_docs_status.py` keeps it complete and true. |
| `PLAYBOOK_GAPS.md` | The 1 October gap audit; its open items are carried in `BACKEND_COMPLETE.md`. |
| `PRODUCT_ONE_PAGE.md` | **B1, the product on one page**: the press release and its questions, as if Colyv had launched; who it is for, how it earns, what is new against Meta and Influencer.in (D-232) |
| `PLAN_TO_WIN.md` | How Colyv earns, what it spends, the pilot, and the work that beats each risk (B7, B8; D-232) |
| `WORKFLOW.md` | The next stretch of the order of work, step by step, with each step's exit test (D-232) |
| `RISK_REGISTER.md` | Every risk that could sink Colyv, by tier, with the best answer to each (B7; D-232) |

## 4. Research: read when the topic comes up

| File | Topic |
|---|---|
| `BILLION_DOLLAR_GAP.md` | What the best platforms have that we do not, as proposed backend items (8 October) |
| `COMPETITIVE_LANDSCAPE.md` | Every competitor, in India and worldwide, and what we have that they do not |
| `ARCHITECTURE_SCALE.md` | Scaling later: each proposal with the measured trigger that would justify it, cheapest step first |
| `research/` | The Mom Test template for interviews with real brands and creators; `research/INTERVIEW_QUESTIONS.md` (what B2 asks, at least 12 brands and 12 creators) and `research/INTERVIEW_OUTREACH.md` (the first messages, the tracker, the session day, the ranked summary), D-232. **No interview notes yet**: every novelty so far comes from desk research, not from users. `research/TAMIL_DESIGN_ROOTS.md`: the Tamil cultural and historical roots every visual choice must trace to, with sources (desk research, version 1). `research/FRONTEND_RESEARCH_2026.md`: the homepage prototype audited with Lighthouse and a WebGL frame counter, research across every frontend area with dated sources, the plan to raise it, and ten open decisions (28 October 2026). `research/LANDING_CULTURE_FIT.md`: each landing-page idea judged for meaning, belonging and product fit, the small Tamil details with a job, and how it is proven with real users (29 October 2026). `research/UI_STYLES_2026.md`: every current interface style (glass, Liquid Glass, bento, neumorphism, claymorphism, neo-brutalism, gradients) judged on evidence for Colyv, and the proposed direction, "granite and light" (29 October 2026; version 2 on 31 October adds Liquid Glass a year on and every other "morphism"). The frontend research set of 31 October 2026, each with dated sources and the decisions it asks for: `research/FEEL_AND_MOTION_2026.md` (what smooth is, physically, and the frame test that proves it), `research/COLOUR_PSYCHOLOGY_2026.md`, `research/INTERFACE_PSYCHOLOGY_2026.md`, `research/AESTHETICS_2026.md` (the benchmarks and a 25-point craft canon), `research/TYPOGRAPHY_2026.md` `research/FUTURIST_FRONTEND_2026.md` (what to use now, as an enhancement, watch, or refuse), `research/REFERENCE_DEVICES_2026.md` (the phones and laptop every budget is measured on) and `research/PEOPLE_RESEARCH_KIT.md` (the sessions with brand owners and creators, ready to run); all checked against primary sources. `research/LANDING_CINEMA_2026.md`: the landing's hero as a film of a living world at dusk, its light, camera and delivery, with three open decisions (5 November 2026). `research/BACKEND_RESEARCH_2026.md`: the backend's engineering against the world's best (API contract, PostgreSQL 18, pgvector, connections, reliability, observability, security, the runtime, learning from the platform), ours against each and what comes next (6 November 2026). `research/FRONTEND_PLATFORM_AND_FLOWS_2026.md`: our web and app code against today's releases (Next.js 16, React 19.3, Motion, web-vitals, Flutter) and the marketplace's flows against the leaders' (6 November 2026) |
| `SURVIVAL_PLAYBOOK.md` | How startups like ours die and the rules that keep us alive: default alive, the numbers to watch weekly, money without selling the company, and founder pay growing step by step (10 October) |
| `GO_TO_MARKET.md` | Coimbatore first: how the pilot finds its first brands and creators |
| `PSYCHOLOGY_AND_TRUST.md` | What makes people trust a marketplace with their money and work |
| `REVENUE_RESEARCH.md` | How we could earn, never by touching deal money: the pilot's first money in one city (30 September). How the leaders earn, every line we could earn from at scale, and what each needs built: `research/MONEY_AT_SCALE_2026.md` (6 November) |
| `PERFORMANCE.md` | Measured response times against the budgets |
| `REVIEW_FINDINGS.md` | Every automated review finding, and what became of it |
| `API_CONTRACT_FINDINGS.md` | What fuzzing the API against its contract found |
| `PROPOSAL_FRONTEND_ARCHITECTURE.md` | **Proposed, 30 October 2026.** The whole frontend in one architecture: forty-one parts (identity, design system, motion, experience, engineering), the colour decision by a test with real users, signature scenes as pre-rendered frames, the landing page cut from 17 sections to 8, and the order of work. Read before any frontend build |
| `FRONTEND_BLUEPRINT_MAPPING.md` | The original blueprint's screens, mapped to the API |
| `DEAL_RECORD_VERIFY.md` | How anyone can check a deal record's seals themselves (public-facing) |
| `DESIGN_DIRECTION.md` | The first design brief ("Modern Tamil"), written before English only (D-054). Read through D-141's rule, a SaaS product first with a Tamil soul; the roots are `research/TAMIL_DESIGN_ROOTS.md` |

## 5. Reference

| File | What it is |
|---|---|
| `api/openapi.json` | The API contract the frontend builds against; tests fail if the app differs |
| `INCIDENT_RESPONSE.md` | **What to do when something goes wrong**: who acts and who is on call, rotating each secret, taking the API down, telling people, postmortems, game days |
| `POSTMORTEM_TEMPLATE.md` | The one blameless template every postmortem is written on, and its rules: when one is due, who reviews it, the 4- and 8-week deadlines for its actions (D-185); `tests/test_postmortems.py` holds every one to it (D-262) |
| `../infra/README.md` | How the AWS setup is created and run |
| `../README.md` | What Colyv is, for a reader outside the team, and how to run it |
| `../SECURITY.md` | How a researcher reports a vulnerability, and what we promise them |
| `RATE_REPORT_METHOD.md` | How the free quarterly city rate report is made, in plain English: what counts, the floors, the rounding, the fingerprint, and what waits on the lawyer (item 84, D-200); changed with the report's rules, as a new method version |
| `RANKING_EXPLAINED.md` | The public page's text: what moves a person or campaign up each list we rank, most important first (`standards/legal.md` section 3.4); changed with the ranking code |

## Keeping this true

A new doc is added to this table in the same pull request that creates it, in the one section that fits. A proposal moves to `decided/` in the pull request that builds it. Research that stops being true is updated or deleted, never left to mislead.
