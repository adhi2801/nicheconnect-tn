# Colyv

**The trust layer for brand–creator deals in Tamil Nadu.** *Colyv is a working name, not yet agreed by both founders or searched as a trademark (`docs/standards/legal.md` section 2); in the code it is NicheConnect TN.*

**For:** anyone meeting the project for the first time: a developer, a reviewer, a partner. **Checked against the code on 7 December 2026**, claim by claim; each number below gives the date it was measured.

[![CI](https://github.com/adhi2801/nicheconnect-tn/actions/workflows/ci.yml/badge.svg)](https://github.com/adhi2801/nicheconnect-tn/actions/workflows/ci.yml)

A local café in Madurai wants three food creators for its opening week. Today that deal runs on DMs and trust: a price agreed in chat, a reel that may or may not go up, a payment the creator chases for a month, and nothing either side can point to when it goes wrong. Colyv turns that into a record both sides can rely on: who agreed to what, what was delivered, and whether it was paid. Every step is sealed so that neither side, nor we, can quietly change it later.

**We never touch the money.** Brands pay creators directly, by UPI or bank transfer. Colyv records that it happened. No licence to hold funds, no float, no money to steal.

---

## What makes it different

| | Typical creator marketplaces ([`docs/COMPETITIVE_LANDSCAPE.md`](docs/COMPETITIVE_LANDSCAPE.md)) | Colyv |
|---|---|---|
| **The agreement** | A chat thread | A deal memo both sides accept, sealed into a **tamper-evident record**: an RFC 6962 Merkle tree (the structure behind Certificate Transparency), anchored by **two independent RFC 3161 timestamp authorities**. Either side can fetch the proof, and anyone holding it can check the deal was not edited after the fact, without trusting us |
| **Proof of delivery** | A screenshot sent over WhatsApp | Links sealed; images re-encoded without their hidden metadata, then sealed. Reading the reach and engagement numbers off a screenshot with a vision model is built and **switched off** until it is measured (below) |
| **Matching** | A black box, or a giant database to scroll | **Matching both ways with its reasons shown**: shared niches, city, past deals. Semantic search over profiles; no contact or bank field is ever embedded |
| **Payments** | The platform holds the brand's money, with the licence, fees and risk that brings | **Payment status only**, with a UPI code the brand scans in its own app (switched off until its notice exists). Each brand's record of paying and each creator's record of delivering, earned from real deals, is shown to the other side before they deal |
| **Pricing** | Guesses | **Fair-rate guidance** from published rate cards: medians shown only when at least five creators back them, with the sample size |
| **Disputes** | Whoever shouts loudest | A neutral timeline of what each side did, built from the record. We record; we do not judge |
| **Local** | Built for Mumbai and Delhi | Tamil Nadu's cities, festivals and seasons. Campaign templates for 16 festivals, for every faith and none; moving festivals dated from the State Government's notified holidays where the year is notified, otherwise marked not confirmed |

---

## AI in the product

Each system does one job, has a measurable output, and a person can see why it decided.

| System | What it does | Model | How it is held to account |
|---|---|---|---|
| **Matching and semantic search** | Ranks creators for a campaign and campaigns for a creator, with the reasons | `Qwen3-Embedding-0.6B` (1,024 dimensions) in **pgvector**, compared exactly; an HNSW index waits on its measured trigger (item 111) | No contact or bank field is ever embedded: a check on field names stops start-up. **Known gap:** a bio or a brief is embedded as written, and a phone number typed into one is not yet screened out (owed, constraint 2). The reasons shown are facts, plus one similarity score |
| **Results read from proof** | Reads views, reach and engagement off a creator's analytics screenshot | Claude (vision), structured output | A scoring script for a labelled set of real screenshots (`scripts/score_proof_reader.py`); the set and its first run are owed (item 7), so it is **switched off** until measured. The API returns a reading beside the screenshot, never replacing it; no screen shows it yet |
| **Brief drafting** | Turns a few sentences from a brand into a campaign draft | Claude, structured output, refusal-aware | Behind a feature switch, rolled out to a keyed share of accounts; the brand edits before anything is published |
| **Search in plain words** | "food creators in Coimbatore under ₹5,000" becomes filters | Fixed rules, no model | The API returns every word it used and every word it could not read, so a screen can show each as a chip to remove; that screen is not built yet |

What comes next for ML is in [`docs/BACKEND_COMPLETE.md`](docs/BACKEND_COMPLETE.md): screening bought audiences from observed reach, and learning to rank from completed deals once the pilot produces them.

---

## Architecture

One deployable FastAPI service, a **modular monolith** with enforced layers: a module may import only from the layers below it, and CI fails otherwise.

```mermaid
flowchart TB
    subgraph clients [Clients]
        web[Website: Next.js]
        mobile[Android and iOS app: framework not yet chosen]
    end
    subgraph api [FastAPI modular monolith: each layer imports only from those below]
        direction TB
        L1[me: views across every module]
        L2[admin]
        L3[matching · insights · passport]
        L4[campaigns · deal memo · payment status · disputes]
        L5[profiles · safety · notifications]
        L6[auth: accounts, sessions, every access check]
        L7[app/core and app/db: shared by every module]
        L1 -- imports from --> L2 -- imports from --> L3 -- imports from --> L4 -- imports from --> L5 -- imports from --> L6 -- imports from --> L7
    end
    clients -- "OpenAPI contract, typed client" --> api
    api --> pg[(PostgreSQL 18 + pgvector)]
    api --> valkey[(Valkey: rate limits, idempotency)]
    api --> dbos[DBOS: durable background jobs]
    api --> s3[(S3: proof files)]
    api -. "retries with backoff, never blocking a request" .-> ext[Claude API · WhatsApp · RFC 3161 timestamp authorities]
```

**Stack:** Python 3.14 · FastAPI · SQLAlchemy 2 · PostgreSQL 18 + pgvector · Valkey · DBOS · Alembic · OpenTelemetry · Sentry · Docker · AWS (Mumbai), described in OpenTofu. Frontend: Next.js 16 for the website, in the same repository; the Android and iOS app's framework (Flutter or Expo) is still the founders' decision, and only a Flutter starter exists so far. The website builds against types generated from the committed API contract, checked in CI; the app starter does not yet.

---

## Engineering, by the numbers

Every number here comes from a tool, not an estimate, with the date it was measured.

| | |
|---|---|
| **240** API operations, on 200 paths (7 December) | One contract (`docs/api/openapi.json`), committed and checked equal to the running app. Any change to it shows up in review, and the website's types are regenerated from it in CI |
| **7,287** tests (7 December) | Run against a real PostgreSQL, never a mock database. **98.46%** of lines and branches covered (the full local run of 7 December 2026 before the restore test landed, D-206); CI enforces 80% overall and 90% for every `service.py` |
| **181** property-based tests (7 December) | Hypothesis checks rules over every input, not just examples: deal stages, payment states, dates, ranking order |
| **Mutation testing** | mutmut, nightly, on 19 rule files chosen for money and trust: 1,792 mutants on 28 November, 14 survivors, each named and accepted (D-091, D-194). Other rule files (fair-rate guidance, the deal record's anchoring, deletion) are not in it yet |
| **Every rule broken on purpose** | A fix counts only when its test is shown failing without it |
| **Contract fuzzing** | Schemathesis generates requests from the contract in CI, without a login: the 27 public operations reach their handlers, the 213 behind login only as far as the login check. No generated request may produce a 5xx |
| **Latency budgets** | p95 ≤ 300 ms reads and ≤ 500 ms writes on seeded data, measured route by route as each is built (last on 26 November; `docs/PERFORMANCE.md`). Lists make a fixed number of queries, proven by tests |
| **Overload** | A busy server answers 503 with `Retry-After` within a second, and never freezes; measured with a load test on 12 October |
| **Supply chain** | Exact pins (`uv.lock`), and in CI: a dependency audit, a licence check, a scan of the API image that fails on any fixable flaw, a CycloneDX SBOM kept with each run, and secret scanning of the full git history |

---

## Security and privacy

- **Login without passwords:** a one-time code by WhatsApp (the sender is built; nothing is sent until the WhatsApp provider's account is set up); passkeys built and ready for the domain; admins on two factors in one request.
- **Every read and write checks the caller** may see or change that exact object: its owner, a party to the deal, or public by design. Denied by default.
- **Retries are safe:** every POST and PATCH outside login takes an `Idempotency-Key` (IETF draft) and replays its first answer, except six never replayed by design (`docs/standards/backend.md` section 1).
- **Errors leak nothing:** one format, RFC 9457 Problem Details.
- **Rate limits on every route** (a 60-a-minute default, tighter per route), each documented in the contract, which a test checks over every operation.
- **India's DPDP Act:** a full personal-data export, account deletion with a 30-day window, each consent recorded with its time (the UPI ID and a connected platform also record the notice version shown); no personal data in logs, traces or error reports, each proven by tests. Embeddings hold no contact or bank field; free text typed into a bio or brief is the known gap above.
- Built to **OWASP ASVS 5.0.0** as the target (D-166): Level 2 on every route, Level 3 on login, tokens, deletion, payment status and the admin API. The chapter-by-chapter verification against it is a release gate before launch, not yet done. Reporting a vulnerability: [`SECURITY.md`](SECURITY.md).

---

## Run it locally

Requires Docker and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env          # fill in local values; never commit .env
docker compose up -d          # PostgreSQL with pgvector, and Valkey
uv sync                       # Python 3.14 and exactly the locked dependencies
uv run alembic upgrade head   # the schema
uv run uvicorn app.main:app --reload
```

`GET http://localhost:8000/healthz` returns `{"status": "ok"}`. The interactive API docs are at `/docs`.

```bash
uv run pytest                                            # the full suite, against your local database
uv run python scripts/seed_dev_data.py --reset           # realistic Tamil Nadu sample data
uv run python scripts/measure_performance.py --explain   # p95 per route, with query plans
uv run python scripts/dev_login.py +919000000001         # an access token for a sample account
```

The scripts refuse to run outside a local environment. Sample phones are `+9190000xxxxx` and emails end in `@example.com`, so no sample row can be mistaken for a real person.

---

## The repository

| Path | What is there |
|---|---|
| `app/` | The API: `core/` (shared), `db/`, and one folder per module under `modules/` |
| `alembic/` | Every schema change, each with a working downgrade |
| `tests/` | Mirrors `app/`, plus the contract, documentation and migration checks |
| `frontend/` | The website, a Flutter starter for the app, the design tokens, and the 3D studies for the landing page |
| `infra/` | AWS in OpenTofu, and the steps to go live |
| `docs/` | Standards, research, the decision log and reports. Start at [`docs/README.md`](docs/README.md) |

**How we work.** Each standard in [`docs/standards/`](docs/standards/) names, in its benchmark table, what enforces each bar. Every product and architecture decision is recorded with its reasons in [`docs/DECISIONS.md`](docs/DECISIONS.md). The non-negotiables (we never hold money, no raw personal data in embeddings, every schema change a migration, every public route rate limited, nothing done until tested) are in [`CLAUDE.md`](CLAUDE.md).

**Not covered here:** the product plan (B1, D-pending), the money and pricing decisions, and the legal answers the validation pack asks for; the twelve dimensions are weighed in each decision in `docs/DECISIONS.md`, not here. **Known gaps** are named where they apply above: free text in embeddings, the unmeasured screenshot reader, mutation testing's reach, and fuzzing behind login.

---

**Status, 7 December 2026:** the backend carries the pilot's whole deal flow, from campaign to sealed, paid deal; what is left is tracked item by item in [`docs/BACKEND_COMPLETE.md`](docs/BACKEND_COMPLETE.md). Nothing is deployed yet and there are no real users: the restore test's first run on AWS, and the first deployment, come before the first user. The website is early: no look is approved yet (the founders choose it from directions tested with brand owners and creators), and no journey is complete end to end. The app has not started beyond a starter. Built in Tamil Nadu by two founders.
