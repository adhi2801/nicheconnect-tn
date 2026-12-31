# Risk register: everything that could sink Colyv, told straight, and the best answer to each

Written 9 December 2026 at Adhi's request ("all the risk, everything, be brutal, and the upgrades to make them the best"). It is step B7's register of risks (CLAUDE.md section 0b). It is shared between both founders (section 0b rule 2), and **both founders approved it on 19 December 2026, and its corrections on 23 December 2026 (D-232 and its addendum; Erode Harish's yes relayed by Adhi)**. It folds in the 32 weaknesses of the review of 7 December 2026 (marked *Issue n*) and the risk tables already in `docs/SURVIVAL_PLAYBOOK.md` and `docs/REVENUE_RESEARCH.md` section 6, which it does not replace.

**How to read it.**
- **Tier:** **KILLER** can end the company. **SERIOUS** costs months, money or trust. **QUALITY** keeps us below the best.
- **Likelihood:** H (expect it), M (could well happen), L (unlikely, costly if it does).
- **The best upgrade** is the strongest answer we know, not the cheapest, with the source or the standard it comes from. Nothing in it is approved by being written here: each goes through section 5's gates and the order of work.
- **Facts are measured, not remembered.** Numbers about the project were counted on 9 December 2026 from `main` at `bee1729` (a commit of 7 December): 210 decisions, 106 Markdown files of which 8 of 103 pass the documents' bar (`docs/DOCS_STATUS.md`), 240 API operations and 7,287 tests (`README.md`, 7 December), 58 git worktrees and 218 local branches on Adhi's machine. Brands interviewed: 0. Creators interviewed: 0. Users: 0. Revenue: ₹0.

---

## The ten that matter most, today

| Rank | Risk | Why it is ranked here |
|---|---|---|
| 1 | **A1. Nobody outside the founders has been asked** | Every other answer depends on it, and it costs nothing to fix |
| 2 | **B1. No proven way to earn** | A product nobody pays for ends when the founders' time does |
| 3 | **C1. Instagram search and a DM are free** | The substitute every brand already has |
| 4 | **F1. No company, no founders' agreement, no IP assignment** | Blocks Meta's review, invoices, contracts and every fix below that needs a legal person |
| 5 | **K1. Process outweighs product** | 210 decisions and 7,287 tests, and 0 users: the effort is pointed at the wrong risk |
| 6 | **G4. Real people cannot sign in yet** | No real login codes or notifications: the product cannot be used by a stranger |
| 7 | **C2. Meta and Google decide whether our edge exists** | Verified numbers, fake-follower facts and results all wait on their reviews |
| 8 | **A3. Not enough brands and creators in one city** | The chicken-and-egg problem kills more marketplaces than anything else |
| 9 | **F4. The code depends on Claude** | If neither founder can maintain it, it is not an asset |
| 10 | **E1. No lawyer or chartered accountant yet** | Thirteen legal questions open, one of them a tax duty that may apply even though we never touch money |

What the ten have in common: **only one of them (G4) is fixed by writing more code.** The rest are fixed by talking to people, registering the company, getting advice, and changing how the founders spend their week.

---

## A. Customers and the market

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| A1 | **Nobody outside the founders has been asked** (Issue 4). Zero interviews, zero brands, zero creators. 240 operations were built for needs no customer has confirmed | KILLER · H | Still zero interviews on 31 December 2026 | The Mom Test (Fitzpatrick): ask about their past, never our idea; count commitments (time, money, an introduction), never compliments. B2: at least 12 brands and 12 creators (D-232, raised from 8 and 5), then five-second tests with 10 and 10 per design direction (`docs/standards/ux.md` section 2). The founders also sell 10 to 20 done-for-you campaigns by hand, which is the strongest interview there is | Both |
| A2 | **Building what nobody pays for.** Features were chosen from research and competitors, not from users | KILLER · M | Interviews rank a problem we have not built for, or none of ours | Every new feature (step C-iii) names the interview finding behind it; a feature no finding asks for stays switched off. Rank by evidence, not by how good the idea sounds | Both |
| A3 | **Not enough brands and creators in one city** (chicken and egg) | KILLER · H | Fewer than 3 applications per campaign within 72 hours (`docs/REVENUE_RESEARCH.md` section 6) | Demand first, one city: the founders line up the niche's brands by hand; the 50 creators those brands want are onboarded before the brands arrive (`PLAN_TO_WIN.md` section 5), then more are invited campaign by campaign. Never two cities before one works. Measure liquidity weekly: share of campaigns that get a good applicant | Both |
| A4 | **The first customers cannot pay monthly.** Local shops buy one campaign at a time | SERIOUS · H | Local monthly-plan conversion under 2% | Pay per campaign and done-for-you for shops; monthly plans for brands selling online and for agencies (`docs/REVENUE_RESEARCH.md`) | Both |
| A5 | **Website first, while creators live on their phones** (Issue 12) | SERIOUS · M | Most visits on phones, sign-up dropping on small screens | Phone-first at 360 px as the standard already demands; installable website (PWA); performance measured on a real budget Android phone (B6). Apps once the website shows the journey works | Adhi |
| A6 | **English only** (Issue 13). Adhi decided English is fine because Instagram is used in English | QUALITY · M | Shop owners in interviews struggle with English screens | Keep every string in the message catalogue (already the rule) so Tamil can be added without a rewrite; ask the question in B2 rather than assume | Both |
| A7 | **The regional wave is taken first.** South India is driving the shift to regional creators, and funded players are moving | SERIOUS · M | A funded competitor launches Tamil Nadu-first | Speed in one city and depth there (local brands, barter deals, Tamil creators) that national players ignore | Both |

## B. Money and the business model

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| B1 | **No proven way to earn** (Issue 1). D-213 lists options A to E; none is tested | KILLER · H | No paid campaign by the end of the pilot's first month | First rupee early: a done-for-you campaign for cash and truth. Willingness-to-pay questions in B2 (the Van Westendorp price questions are the common method), prices set in B8. "Default alive" checked monthly (`docs/SURVIVAL_PLAYBOOK.md` section 1) | Both |
| B2 | **Leakage: brands and creators meet here, then deal elsewhere** (Issue 1). WhatsApp, Instagram DMs, phone calls, email, Telegram, talent managers, meeting in person. Research: more trust brings more leakage (Gu and Zhu, *Management Science*, 2021); a commission doubled the off-platform trips detected (Yingkang Xie and Huaiyu Zhu, "Platform Leakage: Incentive Conflicts in Two-Sided Markets", working paper, April 2022, cargo delivery; not peer reviewed) | KILLER · H | Repeat campaigns between the same pair stop showing up on Colyv | A flat fee, not a cut per deal. Value at every deal: the memo, sealed proof, results from the platform, one report per campaign. The creator's record grows only from deals done here. Brands with a good payment record are shown first to the best creators. Contact inside Colyv until a memo is agreed (proposal, tested in B5). Measure: share of repeat pairs still on the platform. (the founders' payments briefing, 9 December 2026) | Both |
| B3 | **Priced wrong.** Too low to live on, or too high for Tamil Nadu businesses | SERIOUS · M | Many free sign-ups and no upgrades, or no sign-ups | Anchor against what brands pay now (agencies take 15–30%) and price the outcome, not the seats; test two prices with real offers | Both |
| B4 | **Creators prefer platforms that pay them** (Collabstr holds the money and pays out) | SERIOUS · M | Creators ask "who pays me?" in interviews | Stage 1: the brand's public days-to-pay record and the UPI code to scan (built, switched off). Stage 2, after legal advice: optional "protected payment" through a licensed bank-and-trustee account, never our own account; needs both founders to amend constraint 1 | Both |
| B5 | **The Meta Partnership Ads idea depends on Meta's API and ad rules** (D-213 option C) | SERIOUS · M | Meta's review or ad policy refuses the use | Check Meta's own pages in B6 before any build; never make it the only revenue stream | Adhi |
| B6 | **No budget past 90 days** (Issue 32) | KILLER · M | Monthly costs rising with no revenue against them | Costs under ₹35,000 a month until revenue covers them (`docs/REVENUE_RESEARCH.md`); AWS Activate and Startup India credits; a 12-month cash plan in B7 with the default-alive line drawn | Both |
| B7 | **Tax may apply even though we never touch money.** Old section 194-O (now Income-tax Act 2025 section 393) may treat a buyer's direct payment as made through the platform | SERIOUS · M | A CA says yes | Question 1 of the validation pack (`docs/standards/legal.md` section 4), answered in writing before launch; build the record a TDS duty would need only if the answer is yes | Adhi |

## C. Competition and the platforms we depend on

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| C1 | **Instagram search and a DM are free** (Issue 14). Instagram's creator marketplace has served India since 2024 | KILLER · H | Interviewed brands say "I just DM them" and see nothing more | Never compete on discovery alone. Compete where a DM cannot: numbers read from the platform, claimed against actual reach from real deals, the paid-on-time record, fair-rate guidance, barter and local deals Meta ignores | Both |
| C2 | **Meta and Google decide whether our edge exists** (Issues 2, 3, 15). Connected accounts (item 29) are built but switched off; Meta's app review needs business verification, Google's sensitive scopes take weeks | KILLER · M | A refusal, or no company to apply with | Apply the week the company exists. Every feature built so it still works without them: claimed numbers labelled as claimed, results from deal proof. Keep our own first-party data (deal outcomes) as the long-term moat | Adhi |
| C3 | **Meta changes its API or its terms** | SERIOUS · M | Deprecation notices, a permission removed | Read Meta's changelog monthly; YouTube as a second source; nothing in the product depends on one permission alone | Adhi |
| C4 | **Instagram adds contracts or payments** | SERIOUS · M | Meta announces deal tools in the creator marketplace | Our record works across platforms and for deals Meta does not see; move faster on agencies (`docs/REVENUE_RESEARCH.md` section 6) | Both |
| C5 | **Funded Indian competitors copy what works** (Hypee, Elev8or, Wobb, Qoruz, agencies) | SERIOUS · H | A competitor ships our best feature | Features can be copied; a record of real deals cannot. Speed in one city, and the data that only accumulates on our platform | Both |
| C6 | **Agencies and talent managers block us** | QUALITY · M | Creators say their manager will not allow it | An agency plan (D-213 option E) so they gain from us rather than lose | Both |

## D. Trust and safety: people using Colyv against each other

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| D1 | **Fake brands scam creators** (fake collaborations, asking creators to pay, stealing content). Over ₹350 crore in collaborations reported lost to fake talent managers | KILLER · H | The first report of a fake brand | Verified brands before they can post (GST number, a domain email or Meta business verification, checked); a fixed rule shown everywhere: "a real brand never asks you to pay"; report and block (built); every report answered within a stated time | Both |
| D2 | **Fake followers** (Issue 2). Every count today is the creator's own or read from a screenshot | KILLER · H | A brand pays a creator whose reach collapses | The audience-authenticity design document (next in B6): numbers from the platform, claimed against actual, warning signs shown with their method, any flag only at 99.9% measured precision | Adhi |
| D3 | **Fake payment screenshots** | SERIOUS · H | A creator says "marked paid, never received" | Check today's rule; the best is: "paid" counts only when the creator confirms, the UPI reference (UTR) is kept, and a disputed payment shows as disputed on the brand's record | Adhi |
| D4 | **Harassment in messages**, women creators most at risk | SERIOUS · M | Reports of abuse | Block (built), report, limits on first messages, a moderation queue with response times, and a named person who handles it | Both |
| D5 | **Under-18 creators** | SERIOUS · M | A minor signs up | Adults only, with a declared date of birth, confirmed by a lawyer (validation pack question 2) | Both |
| D6 | **No one handles disputes** (Issue 16) | SERIOUS · H | The first dispute has nowhere to go | A written dispute process, evidence from the sealed deal record, a stated response time, the founders as handlers during the pilot | Both |
| D7 | **A wrong "fake" label or bad record harms an honest person** (defamation) | SERIOUS · M | A creator disputes a flag | Facts with their method, never a verdict; a right of reply; a correction process (`docs/standards/legal.md` section 3.12) | Adhi |
| D8 | **Ratings gamed or used to retaliate** | QUALITY · M | Ratings cluster after disputes | Two-sided ratings revealed together, tied to a completed deal, under IS 19000:2022 (`docs/standards/legal.md` section 3.6) | Adhi |
| D9 | **Account takeover changes a creator's UPI ID** | SERIOUS · L | Unusual UPI-ID changes | Re-authentication before a UPI-ID change (built after OWASP ASVS 7.5); keep it, and notify on a second channel | Adhi |

## E. Law and tax

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| E1 | **No lawyer or chartered accountant** (Issue 31). Thirteen questions open (`docs/standards/legal.md` section 4); every **Confirm** rests on desk research | KILLER · M | Launch planned with the validation pack empty | A validation pack before launch, questions 1 to 4 first. Low-cost routes: a law-school legal-aid clinic, Startup India's support, a CA on a small retainer | Both |
| E2 | **Charging before GST and invoices are right** | SERIOUS · H | A first payment taken before a CA confirms | No invoice before the CA confirms GST and invoice rules (already a rule) | Both |
| E3 | **Personal data law (DPDP Act and Rules, 2025)**: no grievance officer named, no privacy impact assessment in the form D-188 asks | SERIOUS · H | Launch with no named officer | Name the grievance officer; write the assessment; notice and consent per purpose; the breach clock in `docs/INCIDENT_RESPONSE.md` rehearsed | Both |
| E4 | **The E-Commerce Rules' 2026 amendments**, reported to apply from 1 January 2027, may make us a marketplace entity | SERIOUS · M | The CA or lawyer says they apply | Validation pack question 3 answered before launch | Both |
| E5 | **Creators' posts without an ad disclosure (ASCI)**, and our part in it | SERIOUS · M | Proof posts missing "#ad" or the paid-partnership label | A disclosure check in the proof step; the brief reminds both sides | Adhi |
| E6 | **Hosting what users post** (IT Act and Intermediary Rules, amended 10 February 2026): takedown clocks, grievance handling | SERIOUS · M | A takedown request with no process | The takedown process (built in part: withheld content) run by the named officer, within the rules' clocks | Adhi |
| E7 | **The name is not protected** (Issue 17). Colyv is Adhi's choice and a working name, not yet agreed by both founders (`docs/standards/legal.md` section 2); no trademark search or filing | SERIOUS · M | Someone else holds the mark in classes 9, 35 or 42 | Trademark search, then filing in two classes, 9 and 35, or 42 (`PLAN_TO_WIN.md` section 3.1), before the domain and the launch; DPIIT recognition makes filing cheaper | Both |
| E8 | **Click-accepted deal memos may not hold up**, and stamp duty in Tamil Nadu is unknown | SERIOUS · M | A dispute where the memo is challenged | Validation pack questions 4 and 7; e-signing if the lawyer says so | Both |
| E9 | **No dark-pattern audit has been run** | QUALITY · M | Launch without it | The quarterly audit against the thirteen banned patterns (`docs/standards/legal.md` section 3.5) | Both |
| E10 | **Open-source licences beyond the default environment are unchecked** | QUALITY · L | A copyleft licence found late | Extend the licence check to every environment and the website's packages | Adhi |
| E11 | **A security incident not reported to CERT-In within six hours** | SERIOUS · L | An incident with no reporting step | The six-hour step in the incident runbook, rehearsed | Adhi |

## F. The company and the founders

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| F1 | **No company, no founders' agreement, no IP assignment** (Issue 6) | KILLER · H | Still unregistered when Meta's review or the first invoice is due | Incorporate (a private limited company if outside investment is ever wanted); a founders' agreement with 4-year vesting and a 1-year cliff, what happens if one leaves, and every line of code, design and the name assigned to the company; a separate company bank account; Startup India (DPIIT) recognition (`docs/standards/legal.md` section 2) | Both |
| F2 | **Two students with limited hours**, one building alone | KILLER · M | Weeks with no progress around exams | A weekly founders' hour (money, numbers, disagreements); hours planned around exams; the order of work keeps two jobs at a time, not ten | Both |
| F3 | **The founders disagree, and it festers** (Issue 28; the D-number clash on pull request #149) | SERIOUS · M | Decisions made by one and undone by the other | Section 0b rule 2 (shared things need both); disagreements written down and settled in the founders' hour, never by a commit | Both |
| F4 | **The code depends on Claude** (Issue 9) | KILLER · M | A founder cannot explain a module or fix a bug without AI | Adhi learns every module in the learning format (his decision); each month each founder fixes one real bug without AI help; every module readable in five minutes (the standard) | Adhi |
| F5 | **Only AI reviews the code** (Issue 8); Adhi is the only human reviewer | SERIOUS · H | A fault reaches users that a person would have caught | Adhi reviews (his decision); a senior engineer as mentor reviewing a sample each month; Harish reviews what touches the frontend | Adhi |
| F6 | **Life pulls a founder away**: exams, a job offer, family | SERIOUS · M | A founder's hours drop for a month | Agree in the founders' agreement what happens; keep the documents good enough that the other can continue (the handoff routine exists) | Both |

## G. The product

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| G1 | **Not live** (Issue 5). Nothing a stranger can open | KILLER · H | No live link by the first interviews | A pilot on AWS Mumbai (D-062) on a real domain, even with one journey, so interviews can show the real thing | Adhi |
| G2 | **The core journey cannot be completed end to end** (Issue 10): brand posts, creator applies, memo, proof, paid | SERIOUS · H | A test user cannot finish | One journey end to end before any other screen (CLAUDE.md section 0b, C-iii) | Adhi |
| G3 | **Features are switched off** (Issue 15): waiting on Meta, WhatsApp templates or the law | SERIOUS · H | A promised feature cannot be shown | A list of every switched-off feature with the one thing each waits for, reviewed weekly | Adhi |
| G4 | **Real people cannot sign in yet, and get no notifications** (Issue 3). Login codes by SMS need DLT registration with TRAI and a sender (MSG91); WhatsApp needs Meta's verification | KILLER · H | The pilot date arrives with test codes only | DLT registration as soon as the company exists; WhatsApp authentication templates; email codes as a fallback; notifications through one reliable channel first | Adhi |
| G5 | **Too complex for a shop owner** | SERIOUS · H | Test users stall on the first screen | Usability tests with 5 people per journey (Nielsen's finding that 5 users find most problems); task success measured (`docs/standards/ux.md` section 9) | Both |
| G6 | **The 3D landing is heavy on budget phones** (Issue 18). Adhi keeps it; Claude owns making it fast | SERIOUS · M | Slow loads on a budget Android phone | Measured on a real budget phone; a still fallback; the Lighthouse budgets (CI) and a real-device budget | Adhi |
| G7 | **The look is not chosen** (B5) | SERIOUS · M | Screens built and rebuilt | Coded prototypes tested with people, chosen by both founders (B5) | Both |
| G8 | **Dark mode cannot be reached and fails the 7:1 contrast rule** (Issue 11) | QUALITY · H | — | Fix the reach and the contrast; tests that check dark mode in dark mode (see I2) | Adhi |
| G9 | **No product numbers** (Issue 30): we would not know if people use it | SERIOUS · H | Launch with no measures | B3: one number for the business, HEART measures per journey, privacy-respecting analytics, the founders' numbers (built in the admin area) | Both |

## H. Matching and AI

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| H1 | **Matching quality is unmeasured.** No test set, no metric | SERIOUS · H | A brand says "these are not my creators" | The Matching v2 design document (next in B6): a test set of 100 real briefs marked by the founders and pilot brands, the share of the top 10 a brand would shortlist, every change required to beat the last | Adhi |
| H2 | **No outcome data to learn from** (cold start) | SERIOUS · H | Ranking cannot improve | Hand-set weights first, learning from shortlists, hires and completed deals once enough exist | Adhi |
| H3 | **Unfair ranking**: new creators never shown; city or gender acting as a hidden proxy | SERIOUS · M | The same creators always on top | Exposure for new creators, a fairness check on each model change, and the published explanation (`docs/RANKING_EXPLAINED.md`) | Adhi |
| H4 | **The text model is weak on Tamil and Tanglish** | QUALITY · M | Tamil briefs match badly | Choose the model by testing on our own briefs, multilingual models included | Adhi |
| H5 | **Our own AI features invent things** (the pitch helper, item 73) | SERIOUS · M | A generated pitch states a false fact | Grounded only in the person's own data, shown as a draft the person edits, labelled; `docs/standards/legal.md` section 3.16 | Adhi |

## I. Engineering, security and reliability

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| I1 | **`main` is red today** (Issue 19 was a flaky Lighthouse; this time it is a real fault). The A4 change landed without ever running in CI, and Lighthouse now crashes on `/sign-in`; the order of work says step A is done | SERIOUS · H | Red CI on `main` | Nothing lands on `main` without green CI on that exact commit; the order of work's status read from CI, not typed. **Closed 9 December 2026:** `main` green again on `1d8de42` (D-219, D-220) | Adhi |
| I2 | **Tests that lie** (Issue 7): dark-mode accessibility checks that ran in light mode | SERIOUS · M | A fault ships that a test "covered" | Every rule broken on purpose and seen to fail (the standard); the mutation floor (nightly, green 7 to 9 December); test code reviewed as hard as product code | Adhi |
| I3 | **Weekly dependency advisories, no automatic updates** (Issue 20) | SERIOUS · H | `main` turned red by an advisory (it happened, D-215) | Dependabot or Renovate grouping patches, merged after green CI; a stated time to fix a critical advisory | Adhi |
| I4 | **Backups not yet restored on AWS** (Issue 21). The monthly restore test is built (A2); its first run on AWS is owed | SERIOUS · M | No restore run before the first user | Run it on AWS before the first user (D-062), then monthly, with the time to restore written down | Adhi |
| I5 | **Nobody is alerted when it breaks** (Issue 22): no monitoring sink | SERIOUS · H | The founders hear of an outage from a user | Traces and metrics to one free-tier sink, an uptime check from outside, an alert to a founder's phone | Adhi |
| I6 | **Payments partly audited** (Issue 23; audit C16 next) | SERIOUS · M | — | Finish C16 to the standards | Adhi |
| I7 | **The deal modules import each other** (Issue 24) | QUALITY · M | A change in one breaks another | Break the cycle before phase 2, as the layers rule already plans | Adhi |
| I8 | **A data breach** (phone numbers, UPI IDs) | KILLER · L | Unusual access in logs | A threat model (B6), least privilege, encryption, an outside penetration test before launch, private vulnerability reporting (built) | Adhi |
| I9 | **The repository is public.** Security design, business logic and plans are readable by anyone | SERIOUS · M | A competitor or attacker reads the plans | Decide before launch whether it stays public; secret scanning (built); nothing secret ever committed | Both |
| I10 | **The AWS bill grows unseen** | SERIOUS · M | A bill above plan | AWS Budgets with alarms; the monthly cost in the founders' numbers | Adhi |
| I11 | **Fragile developer setup** (Issue 25) | QUALITY · H | A fresh machine cannot run the project in an hour | One command from clone to running, tested on a clean machine | Adhi |
| I12 | **One AWS region** | QUALITY · L | — | Backups copied to a second region; enough for the pilot (scale posture) | Adhi |

## J. Running the service

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| J1 | **No support channel** | SERIOUS · H (at launch) | Users with nowhere to ask | One support inbox and a WhatsApp Business number, stated response times, answers turned into help pages | Both |
| J2 | **No grievance officer named** (the law asks for one) | SERIOUS · H | Launch without one | Name one founder, publish the contact, run the clocks | Both |
| J3 | **Onboarding by hand does not scale** | QUALITY · M | Founders spending days onboarding | Fine for the pilot (do things that do not scale); automate what repeats | Both |

## K. How we work

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| K1 | **Process outweighs product** (Issue 27). 210 decisions, 106 documents (8 passing their own bar), 7,287 tests, and no users | KILLER · H | Another month with more documents and no customer conversations | Until the first 10 paying brands, at least half of founder hours go to customers. A document is written when a decision needs it, not before. Standards stay (they are an asset); their scope waits for evidence | Both |
| K2 | **58 worktrees and 218 local branches** (Issue 26) | QUALITY · H | Work lost or done twice | Clean up: one worktree per job in flight, branches deleted once landed (with approval, never a forced delete of unmerged work) | Adhi |
| K3 | **More than two jobs at a time** (Issue 29) | QUALITY · M | Several half-done jobs | Two jobs at a time (section 0b) | Adhi |
| K4 | **Status written by hand drifts from the truth** (step A marked done while `main` is red) | QUALITY · H | A status line that CI contradicts | Status lines that a check can verify, as the memory rule "lock every rule" asks | Adhi |

## L. Reputation

| # | Risk, and the truth today | Tier · likelihood | Warning sign | The best upgrade | Owner |
|---|---|---|---|---|---|
| L1 | **One scam story goes viral** | KILLER · M | The first public complaint | D1 to D6 done before launch; a public, fast, honest answer the same day; the incident runbook | Both |
| L2 | **Seen as pushing creators' rates down** | SERIOUS · M | Creators complain the guidance is low | Fair-rate guidance from real deals, shown with its method (`docs/RATE_REPORT_METHOD.md`), never set by us | Adhi |
| L3 | **Political or community marks in the design** | QUALITY · L | — | The rule already in place (D-143), and the roots reviewed by both founders | Both |

---

## What fixes the most killers fastest

Seven moves, in the order of work (CLAUDE.md section 0b), cover most of the KILLER rows:

1. **Interviews and hand-sold campaigns** (B2): A1, A2, A3, B1, B3, C1, and the evidence for K1.
2. **Register the company and sign the founders' agreement**: F1, and it unblocks C2, G4, E7 and E2.
3. **Apply to Meta and Google, and register for DLT, the week the company exists**: C2, G4.
4. **A validation pack from a lawyer and a CA**: E1, B7, E3, E4, E8.
5. **A live pilot with one journey working end to end**: G1, G2, and real interviews.
6. **Founder hours rebalanced toward customers**: K1, F2.
7. **The two design documents** (Matching v2, audience authenticity): D2, H1, and the edge in C1.

## What this register does not know

- It is written from the repository and desk research. **No customer has tested any assumption in it**, so its likelihoods are judgement, not measurement. B2 will change them.
- Legal and tax rows are research, not advice; each marked question goes to the validation pack.
- It was written by Claude for Adhi on 9 December 2026. Erode Harish approved it (D-232, relayed by Adhi) **without reading it himself**; an independent agent review read it on 23 December 2026.

## How it is kept

- Read in the weekly founders' hour; each owner says what moved.
- A risk changes tier or likelihood only with the evidence named in the same commit.
- A new risk is added when found, not saved for later.
