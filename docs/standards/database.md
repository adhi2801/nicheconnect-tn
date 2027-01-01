# Database Standard

**For:** anyone adding or changing a table, migration, index, query or pgvector use, read in full before the first file (`CLAUDE.md` section 6). **Checked against the code on 20 November 2026, at `4a87b6c`** (`main` at `b2dcbbd` merged in): the whole file was read against the code and the workflows, and every count against the catalogue of a fresh database migrated to head that day (58 tables, 75 migrations, head `578a45512fe0`), not the models; every count below held unchanged. Corrected that day, after the independent review of 19 November: what the embedding tables hold, and the network calls made inside a transaction, three places (gap 5). The check of 18 November, at `97d08e6`, corrected ten claims before it: the timestamp exceptions, the booleans, the nullable columns, the `ON DELETE` counts, the checks and unique keys, the tables without `updated_at`, the sealed tables' count in section 8, the refusing downgrades and their list, and gap 1's recovery targets, decided since (D-168). The corrections of 14 October are kept in section 10.

**The bar** is `CLAUDE.md` section 7.0. The database is the last line of defence: **a rule the database can enforce, it must**, so a bug in the code, a script or a hand-written query still cannot break it. The practice comes from PostgreSQL's own documentation, the PostgreSQL wiki's "Don't Do This", GitLab's and Stripe's published migration practice, and Squawk (sources in section 12). Each rule says what **enforces** it. A rule nothing enforces is marked *(review only)*.

Rules marked **(decision)** need a founder decision in `docs/DECISIONS.md` before first use. Rules marked **(not yet used)** apply the first time the situation arises.

**The twelve dimensions** (`CLAUDE.md` section 5, D-139), and where this standard serves each:

| Dimension | Here |
|---|---|
| Quality | Every rule names its enforcement; the schema is read by tests, section 3 |
| Architecture | One database, tables owned by modules (`backend.md` section 1); pgvector in the same database, section 5 |
| Security | Bound parameters only (7); the app's own database login, rows only, section 8 |
| Privacy and law | No personal data in embeddings, every personal column exported or explained, section 4; every table erased, emptied, held or not personal on deletion (D-122), section 3 |
| Trust and safety | Append-only, sealed records nobody can quietly rewrite, section 3 |
| Performance | Indexes (5), keyset pages and fixed query counts (7), statement timeouts |
| Research | Section 12 |
| Novelty, design, business | Judged against the published practice of the companies that run the largest databases (section 0), not against competitors. What the screens need is `backend.md` |
| Reliability | Backups, a restore tested on a schedule and the recovery targets (sections 0 and 8) |
| Maintainability | Expand, migrate, contract; every migration with a working downgrade (section 6); names from one convention (section 1) |

---

## 0. The benchmarks we beat (Adhi, 6 November 2026: "sky high")

Each row: the strongest published practice, with its source; ours against it; what enforces it; whether it holds today. A row marked **(decision)** binds once a founder approves it.

| Benchmark | What the leader publishes | Our bar | Enforced by | Today |
|---|---|---|---|---|
| **Changing a live schema without downtime** (Stripe) | Four phases for moving hundreds of millions of rows: dual writing, changing the read paths, changing the write paths, removing the old data ([Stripe, "Online migrations at scale", 2 February 2017](https://stripe.com/blog/online-migrations)) | Expand, migrate, contract for any table holding real data (section 6); no migration that locks a table people use | Squawk on every new migration in CI; the round trip (upgrade, downgrade, upgrade) on a fresh database | **Holds** |
| **A backup is only real once restored** (GitLab) | GitLab's outage of 31 January 2017 lost about 5,000 projects because every backup method had silently failed: "nobody was responsible for testing this procedure" ([GitLab postmortem, 10 February 2017](https://about.gitlab.com/blog/postmortem-of-database-outage-of-january-31/)) | A restore into a scratch instance, checked as the app's own login against production (the migration version, pgvector, DBOS's schema, the login's rights, the sealed rows by count and md5, every table's rows), before the first user and then **monthly, automatically**, its result alerting on failure; a named owner | The restore task, `app/db/restore_check.py` (item 90, D-206), its Sentry cron monitor, and its tests: `tests/test_restore_check.py` against real PostgreSQL, `tests/test_restore_copy.py` against moto, `tests/test_restore_check_infra.py` on its IAM rights | Built, never yet run on AWS, since nothing is deployed: gap 1, the first run owed before launch |
| **How much can be lost, how fast it comes back** (AWS) | RDS ships transaction logs to S3 every five minutes and restores to any second in the retention window ([AWS RDS point-in-time restore](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html)) | At most **5 minutes** of data lost and **1 hour** to restore (**approved, D-168**) | Measured by every monthly restore (D-206): the time to an available copy against the hour and the data lost against the 5 minutes, in one result line kept 400 days; the 5 minutes is recorded without failing until three runs have measured it and a decision sets its threshold | Decided; not yet measured (the first restore on AWS is owed) |
| **The database keeps the rules, not only the code** (PostgreSQL) | Constraints, foreign keys and triggers are the database's own guarantees ([PostgreSQL documentation, constraints](https://www.postgresql.org/docs/current/ddl-constraints.html)) | A rule the database can enforce, it does: checks, foreign keys, unique keys, append-only triggers on the sealed records (section 3) | Schema tests that read the catalogue; a test per rule that a hand-written query is refused | **Holds** |
| **No query per row, every foreign key indexed** | (the practice of every large PostgreSQL user) | A fixed number of queries per list, whatever its length; an index on every foreign key | A query-count test on every list; a catalogue test over every foreign key | **Holds** |

What moves a row from **(decision)** to binding: a founder's yes, recorded in `docs/DECISIONS.md` (`CLAUDE.md` section 5), with its enforcement built in the same change.

---

## 1. Naming

- Tables: singular `snake_case` (`brand`, `campaign`, `deal_memo`). Columns: `snake_case`; foreign keys `<table>_id`. *(review only)*
- Timestamps end `_at` and are `TIMESTAMPTZ`. **Enforced by** `tests/test_schema_rules.py` for the type: every `_at` column is `TIMESTAMPTZ`, and no column is a timestamp without a zone. That every moment ends `_at` is *(review only)*: three read as a phrase instead (`brand_domain.checking_since`, `connected_account.verified_as_of`, `deal_record_checkpoint.covers_until`).
- Dates end `_on` where it reads naturally, or are a phrase that says the date (`booked_until`, `figures_as_of`, `post_date`). *(review only)*
- Booleans read as a true-or-false statement: `is_…`, `has_…`, or a predicate such as `auto_approved`, `handle_matches`, `disclosure_required`. The schema's 14 booleans: none is `is_…`, twelve read as predicates, and two do not (`deal_memo.draft_review`, and `passkey.backup_state`, WebAuthn's own name for the flag). *(review only)*
- Constraint names come from the naming convention on `Base.metadata` (`app/db/base.py`): `pk_%(table_name)s`, `fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s`, `uq_%(table_name)s_%(column_0_name)s`, `ck_%(table_name)s_%(constraint_name)s`, `ix_%(table_name)s_%(column_0_name)s`. A check's name says the rule in words (`ck_account_attribution_code_means_invite`), because it is what an error message names and what a test matches.

## 2. Column types

| Data | Type | Never | Enforced by |
|---|---|---|---|
| Primary key | `UUID`; **`uuidv7()`** (RFC 9562's time-ordered UUID, so inserts stay in index order and ids sort by creation; PostgreSQL 18, D-047). The 15 tables made before 26 September keep `gen_random_uuid()`; two tables keyed by their owner's id (the embeddings) have no id of their own | serial integers exposed in the API | `tests/test_schema_rules.py`: a new table without `uuidv7()` fails |
| Timestamps | `TIMESTAMPTZ`, stored in UTC, `server_default=now()` | `TIMESTAMP` without time zone | `tests/test_schema_rules.py` |
| Time of day | `TIME`, meaning Tamil Nadu time, said on the column (quiet hours, D-079) | a string | *(review only)* |
| Money | `BIGINT` whole paise (D-015), on a table with a `currency` column checked to `'INR'`. One exception: an application's quote answers a campaign and is in its currency | `FLOAT`, `REAL`, `NUMERIC`, `MONEY` | `tests/test_schema_rules.py` |
| Short text | `VARCHAR(n)` with a real limit | unbounded `VARCHAR` | `tests/test_schema_rules.py` |
| Long text | `TEXT` with a length `CHECK` | `TEXT` with no limit | `tests/test_schema_rules.py` |
| Allowed values | `VARCHAR` + `CHECK` listing them, built from the same tuple as the API's `Literal`; `app/core/literals.py` stops the app starting if the two drift | free text; Postgres `ENUM` (an allowed value cannot be removed from one) | `tests/test_schema_rules.py` (no enums); `ensure_same_values` at import |
| Tags | `TEXT[]` with a cardinality `CHECK`. From a fixed vocabulary (niches, languages, muted types): a containment `CHECK` against it. Free text (cities): each element is limited by the API | comma-separated strings | the `CHECK`s; `tests/test_check_constraints.py` |
| Email | `VARCHAR(320)`, stored lowercase by a `CHECK` (`email = lower(email)`), so a plain unique constraint is case-insensitive | case-sensitive uniqueness | the `CHECK` |
| Phone | `VARCHAR(16)` in E.164 | local formats | `CHECK`s on `account`, `otp_challenge` and `account_phone_change` (`new_phone_format`) |
| Embeddings | `vector(<dim>)`, the dimension fixed by D-052 | | `tests/modules/matching/test_embedding_model.py` |
| Words for matching | `tsvector`, a stored generated column computed from the text in the row, in matching's config, deferred in the model (D-173: `creator.bio_words`, `campaign.brief_words`) | written by the app; computed per request | `tests/modules/matching/test_stored_words_model.py` |

- Every table has `id`, `created_at` and `updated_at`, except the named ones: the two embedding tables are keyed by their owner; seven of the eight append-only tables have no `updated_at`, because they are never updated (dispute events, sealed later by item 99, keep one that always equals `created_at`); `deal_record_entry`'s moment is `recorded_at`, inside its seal (D-057). **Enforced by** `tests/test_schema_rules.py`. The app sets `updated_at` in the same statement as every change. *(review only)*
- `NOT NULL` is the default. A nullable column says what NULL means, in a comment beside it in the model ("NULL means never published"). *(review only)*: the schema has 181 nullable columns.

## 3. Integrity

- Every relationship has a real `FOREIGN KEY` with an `ON DELETE` chosen for it: `CASCADE` for a person's own things; `RESTRICT` for records of money and deals, which must never vanish as a side effect; `SET NULL` where history must outlive a link. Today, of 92 foreign keys: 52 `CASCADE`, 30 `RESTRICT` and 10 `SET NULL` (counted in `pg_constraint` at revision b7e40c92d1f6, 31 December 2026). **Enforced by** `tests/test_schema_rules.py`, which fails on PostgreSQL's unchosen default (`NO ACTION`). Why each was chosen goes in the migration's docstring. *(review only)*
- **Every business rule the database can hold, it holds**: uniqueness (one memo per application), ranges and allowed values, "both or neither" pairs (`(quiet_from IS NULL) = (quiet_until IS NULL)`), and implications (`confirmed_at IS NULL OR marked_paid_at IS NOT NULL`). 322 checks, 46 unique constraints and 12 further unique indexes on 20 November 2026.
- **Each one has a test that writes the forbidden row with raw SQL and watches the database refuse it, by name** (`pytest.raises(IntegrityError, match="<rule>")`). **Enforced by** `tests/test_schema_rules.py`, which fails if any rule is never named by a test. It is a name check, so it proves each rule is named, not that its test is right. On 14 October it found 21 rules no test named; `tests/modules/test_database_refusals.py` now breaks each. One rule cannot be broken alone and is named there with the reason.
- **The models and the migrations hold the same checks.** `alembic check` compares columns, indexes and keys but not checks; `tests/test_check_constraints.py` compares those.
- **Append-only tables refuse every change at the database**: `UPDATE`, `DELETE` and `TRUNCATE` are refused by trigger on the deal record (its entries, checkpoints and outside timestamps) the admin log (D-057), dispute events (item 99), deal notes (item 17, D-128), deal feedback (item 77, D-136) and corrected payment references (D-261). **Enforced by** `tests/test_schema_rules.py` and each table's model tests. **And by permission**: the app's own login may only read and insert on these eight tables (section 8), so a change is refused before a trigger is reached, and the login cannot switch the triggers off (`tests/modules/test_app_role.py`). Only the owner, used by the release step alone, could.
- **Deleting an account** (item 6, D-122) deletes its own rows, empties the `account`, `brand` and `creator` rows deals point at, and keeps what a law may require under a retention setting left unset until the validation pack gives the period. `account.deleted_at` is the one `deleted_at` column: the row stays as "someone who left", its phone NULL, which only a deleted account may be (`ck_account_phone_until_deleted`). Every table is placed exactly once in `app/modules/me/account_deletion_registry.py`. **Enforced by** `tests/modules/me/test_account_deletion_registry.py`, and `test_account_deletion_erasure.py`, which fills every erased table and counts each empty for the person and untouched for a bystander.

## 4. Personal data and embeddings

- Tables with a `vector` column never contain raw personal data: phone, email, bank, UPI, government IDs, legal names (constraint 2). The two embedding tables hold no personal data: the creator's or the campaign's id, the vector, a hash of the text it was made from (`source_hash`), the model's name, and when the row was made and changed (`app/modules/matching/models.py`).
- Embedding input is built by one function from allow-listed fields, and every value has its contact details cut out first: a phone number (a landline, or a mobile spelled out in English or Tamil words, too), an email, a UPI ID, a messaging link, bank details (an account number, an IFSC code, a PAN) or an Instagram or YouTube handle typed into a bio or a brief, read through a folded copy so full-width, Tamil and Devanagari digits count (`without_contact_details` in `app/core/text_flags.py`, D-221, widened by D-228). A handle is cut but never flagged to people, and a GSTIN is kept: it is a business's public tax number. A field's name being safe says nothing of what a person typed into it. **Enforced by** `tests/modules/matching/test_embedding_input_model.py`: every creator and campaign column is declared embedded or deliberately not, a field that looks private cannot be declared, no private value reaches the text, and a contact detail typed into an allowed field does not either; and by `tests/core/test_text_flags_properties.py`, where nothing the contact flags would catch survives the cut and a second cut changes nothing. **Not yet cut, and owed** (D-228 lists each): a number mixing digits and words, groups of three with wide padding (`987 - 654 - 3210`), a lower-case PAN, an account number with its word after it, a bare `@handle` with no platform named, an obfuscated UPI ID (`priya [at] okaxis`), an `@` with spaces around it (`priya @ gmail.com`); handles on other platforms (`x.com/`, `linkedin.com/in/`, `facebook.com/`, `threads.net/@`, `snap: @`); an account number after a Tamil label (`கணக்கு எண்`), on the next line, more than 25 characters after its word, or grouped with dots; an IFSC or PAN with a space inside (`SBIN 0001234`, `ABCDE 1234 F`); an Aadhaar number (`2345 6789 0123`), a government ID `database.md` section 4 names; a number broken by an emoji or a letter O (`98765 📞 43210`, `98765 4321O`); and a spelled-out number with "and" in it; and the keyword-search columns `bio_words` and `brief_words` still hold the digits.
- Bank and UPI identifiers are not stored unless a founder decision says otherwise. UPI IDs: D-085, in `creator_upi`, and in `creator_upi_change` while a new one waits, with consent, never with a phone number in it (D-256).
- Every table is in the person's data export or listed in `export_service.NOT_EXPORTED` with the reason. **Enforced by** `tests/modules/me/test_export_api.py`.

## 5. Indexes

- **Every foreign key is indexed** by an index whose first column is the key (a unique constraint counts). Without one, deleting the parent row scans the whole child table (PostgreSQL documentation, section 12). A partial index counts only when it leaves out nothing but NULLs: one limited to open rows cannot find a closed one. **Enforced by** `tests/test_schema_rules.py`, with no exceptions since item 98 indexed the four that lacked one on 14 October.
- Every column used in a `WHERE`, `ORDER BY` or `JOIN` on a list has a supporting index, composite in filter-then-sort order (`(account_id, created_at)`). *(review only)*; the query counts in `tests/query_counts.py` catch the per-row queries, not a missing index.
- Partial indexes for hot subsets (`WHERE status = 'open'`, `WHERE read_at IS NULL`). GIN for array or JSONB containment **when a query uses it**: `creator.niches` has one; campaigns' niches and cities do not, because measured at 20,000 campaigns the planner chose the open-campaign index and filtered (D-017).
- **No index without a query that uses it.** A new hot query shows its `EXPLAIN (ANALYZE, BUFFERS)` plan in the pull request. *(review only)*
- pgvector: no vector index yet. Exact search is right at pilot scale. HNSW with `vector_cosine_ops` comes when a table has enough real embeddings to need it, with its build parameters **(decision)** chosen after measuring recall.

## 6. Migrations

- Generated with `uv run alembic revision --autogenerate`, then **read and edited by hand**. The docstring says what changes, why, each `ON DELETE` choice, the data impact, and what the downgrade does. One logical change per migration, named for it: `add notification_preference (D-079)`. *(review only)*
- **One new migration in flight at a time** (`CLAUDE.md` section 1), so the chain cannot fork. **Enforced by** `tests/test_migration_check.py` (exactly one head) and a check that the test database is current before any test runs.
- Every migration has a working `downgrade()`. **Enforced by** CI: `upgrade head`, `downgrade base`, `upgrade head` on a fresh database, then `alembic check` for drift.
- **A downgrade that would destroy data that can never be recovered refuses** while that data exists (the admin log, invitations, answered dates, attribution, proof files and their readings, UPI IDs, blocks, the deal record's kinds, reports for impersonation or intimate content, takedowns, admins' authenticators, brands' verified domains, new UPI IDs waiting their 24 hours, new phone numbers waiting their 72 hours, or their 7 days without the current number, and how each was proved, data exports being prepared or with a file still stored, passkeys, notices that one of a person's sessions was ended, admins' clearances of look-alike brand names, accounts waiting to be deleted or deleted, counter-offers on quotes, numbers holding both a brand and a creator account, memos sealed with their deliverables, deal notes, brands' saved creator lists, creators' campaign alerts, barter shipments and their sealed entries, connected accounts and the deletions Meta asked for, feedback on finished deals, assistants' tokens, drafts and memos sealed with terms version 3, images on drafts and their sealed cleanings, brand team memberships and invites, notices telling creators a brand changed hands, direct offers with their hidden campaigns, applications and sealed entries, brand hand-overs and offers of one, sign-ins limited as possibly a new holder of the number, recovery codes, two open reports by one person about one item), with a message saying why. Losing it must be a deliberate act, not a rollback. Forty-seven migrations do this. **Enforced by** `tests/modules/test_refusing_downgrades.py`, which writes the guarded data and runs each real `downgrade()` on the test's rolled-back connection; it also fails if a migration starts or stops refusing without its list changing (item 98).
- **No migration may block writes on a table that holds data.** **Enforced by** Squawk 2.65.0 in CI on every migration a branch adds (D-050; `.squawk.toml` says which rules are off and why):
  - a new constraint on an existing table is added `NOT VALID`, then validated in a separate step (D-089 is the latest example);
  - indexes on existing tables are built `CONCURRENTLY`;
  - a change to an allowed-values list is staged: the new check beside the old, swap, validate.

  New, empty tables may have their constraints and indexes created whole.
- **Expand, migrate, contract** for changes to tables with real data: add the new column nullable or defaulted; deploy code that writes both and backfill; switch reads; drop the old one in a later migration. Never rename or drop a column in the same deploy as the code that stops using it (Stripe and GitLab, section 12). **(not yet used)**: no table has real data yet.
- Backfills are separate from schema migrations, batched (at most 1,000 rows per transaction) and re-runnable. **(not yet used)**
- Never edit a migration merged to `main`. Write a new one. *(review only)*

## 7. Queries

- SQLAlchemy 2.0 `select()` style. Raw SQL only with bound parameters, never string formatting (OWASP). **Enforced by** ruff's S608 rule in CI, in `app/` and in tests.
- Lists are bounded: keyset pages (`(created_at, id) < cursor`), never `OFFSET` (none in `app/`), or a whole list only where a rule caps it (`backend.md` section 2).
- A request makes a fixed number of queries whatever its page size. **Enforced by** a query-count test on every list (`tests/query_counts.py`; `backend.md` section 6).
- Never `SELECT *` in raw SQL. *(review only)*
- Transactions stay short: no network calls inside them. A row a rule depends on is locked before the rule is checked (`backend.md` section 5). *(review only)* for the first; concurrency tests prove the locks. Three exceptions today (gap 5): submitting proof or a draft asks S3 for each file's size while the file rows are locked (`app/modules/deal_memo/proof_file_service.py`); the job that cleans a file checks it, reads it from S3 and writes the clean copy while holding its row (`app/modules/deal_memo/proof_cleaning_service.py`, `FOR UPDATE SKIP LOCKED`); and downloading a data export reads the file from S3 and destroys it while the export's row is locked (`app/modules/me/data_export_service.py`), so two downloads at once hand it over once.
- Every connection has a statement timeout (5 s by default, `DB_STATEMENT_TIMEOUT_MS`), the pool uses `pool_pre_ping`, and a request waits at most `DB_POOL_TIMEOUT_SECONDS` for a connection before a 503 (D-093). Set in `app/db/session.py`.

## 8. Operations

- **Backups:** automated, with point-in-time restore to any second in the window: 14 days in production, 1 in staging; deletion protection and a final snapshot in production; storage encrypted; not publicly reachable (`infra/modules/app/data.tf`). Described, not yet deployed.
- **A restore is tested before launch** (D-062), and monthly after (item 90, D-206): `app/db/restore_check.py` restores into a private, encrypted scratch instance, checks it as the app's own login against production (section 0's row), records the recovery time and the loss, and deletes it whatever happens; a second, sweep-only run four hours later, under a role that may only describe databases and delete a tagged copy and with no database login, deletes any copy still standing (D-206 addendum, 3 December 2026). Production is read through a read-only connection, and the task fails at its start in staging or production without a Sentry address, where a failure would reach nobody (D-206 addendum). A backup never restored is not a backup. **Built and tested locally, against real PostgreSQL and moto; never yet run on AWS**: nothing is deployed.
- **Recovery targets (D-168):** at most 5 minutes of data lost and 1 hour to restore, each monthly restore's time written down against them.
- **Watching it:** Performance Insights and PostgreSQL logs to CloudWatch are on in production. A weekly slow-query report from `pg_stat_statements` against the budgets is item 95 **(not yet built)**.
- **The app's database login owns nothing and can only read and write rows** (item 97, D-100):
  - `app_writer`, a role without a login, holds the rights: `SELECT`, `INSERT`, `UPDATE` and `DELETE` on every table; only `SELECT` and `INSERT` on the seven sealed tables; no `DELETE` on `takedown`, whose rows the IT Rules keep (item 52); only `SELECT` on `alembic_version`; no `TRUNCATE`, no ownership, nothing that creates objects. Migration `0dbcaacb1030` grants them, and later tables get the row rights by default; a later sealed table revokes the rest itself.
  - `nicheconnect_app`, the login the API and the nightly task use, is a member. The release step (`app/db/prepare.py`, the migration task) is the one thing that connects as the owner: it runs the migrations, makes DBOS's schema with `app_writer`'s access, and sets the login's password, sent as a SCRAM verifier so no log can hold it (`app/db/roles.py`).
  - **Enforced by** `tests/modules/test_app_role.py`, which reads every table's rights from the catalogue, shows the login refused at each way around the rules, and runs a whole deal, a dispute and a report through the API on it; and by CI, which runs the suite as that login and only the tests marked `owner` as the owner (`testing.md` section 4).

## 9. Test data

- `scripts/seed_dev_data.py` creates realistic Tamil Nadu sample data (brands, creators across cities and niches, campaigns in each status) for local development and performance checks.
- Seed data uses obviously fake contact details: phones from `+9190000` (a range that still passes the database's Indian-mobile rule) and emails `@example.com`.
- Never copy production data to a local machine. Tests and load tests run against their own throwaway data and roll it back.

## 10. Gaps, named

**Corrected on 14 October**, each found by reading the catalogue: the app's database user (it owned every table: fixed by item 97); every foreign key indexed (four were not: fixed by item 98); dispute events sealed (they were not: fixed by item 99); every table having `id`, `created_at` and `updated_at` (six named exceptions); booleans named `is_…` (none are); dates named `_on` (three are not); a GIN index and a vocabulary check on every tag list (one index, and cities are free text); allowed values tied "in tests" (stronger: at import); restores "quarterly" (monthly, as item 90 says); and the sample phones (`+9100000000xx` cannot be stored).

**Closed the same day** (D-100): the app connecting as the table owner (item 97), four foreign keys without a usable index (item 98), dispute events unsealed (item 99), and the refusing downgrades untested (item 98).

| # | Gap | Risk | Acting on it |
|---|---|---|---|
| 1 | **No restore has ever run on AWS**: the monthly restore test is built (item 90, D-206) but nothing is deployed, so the recovery targets (D-168: 5 minutes lost, 1 hour back) are decided but never measured | A backup that fails when needed | D-062 point 5: the first run by hand on staging, then production, before the first user; then monthly; the loss's threshold set from the first three measured runs (D-206) |
| 2 | **No slow-query report** | Slow queries found by users, not by us | Item 95 |
| 3 | **Free-text cities are limited per element only by the API** | A script writing directly could store a very long city | A per-element length check when the campaign table next changes |
| 4 | Several rules are *(review only)*, among them nullable columns explaining NULL and `EXPLAIN` plans in pull requests | They hold only while someone reads for them | Each gains a test when one is practical; eleven gained one on 14 October, and the app's login, the indexes and the refusing downgrades the next change |
| 5 | **Network calls inside a transaction** (section 7): S3's size check per file under the proof submission's row locks, the cleaning job's S3 read and write under its row lock, and the export download's S3 read and delete under the export's row lock | A slow S3 holds row locks and a pooled connection for up to 30 s a call (the S3 client's whole limit: 2 tries, each connect 3 s and each wait for bytes 8 s; `app/core/storage.py`, D-186), once for each file of a proof, and the submission and the download are requests a person waits on | The size check and the cleaning job's calls moved outside the lock, with the rows re-checked after; for the download, whether the lock may cover the hand-over (it is what makes it happen once) is a founder's decision. A separate approved change, needing an item in `docs/BACKEND_COMPLETE.md` |

## 11. How this file is kept true

- Re-checked against the migrated database whenever it is read for work, and at least monthly with `docs/PLATFORM_AND_TECH_PLAN.md`'s review.
- A rule with known exceptions names them in its test, and the test fails both when a new table breaks the rule and when an exception is fixed without the list changing, so neither this file nor the test can drift from the schema.
- A rule found untrue is corrected in the same change (`docs/README.md` section 0).

## 12. Sources

Links checked on 14 October 2026; later links on the dates beside them.

- PostgreSQL 18 documentation: [UUID functions, `uuidv7()`](https://www.postgresql.org/docs/18/functions-uuid.html); [constraints](https://www.postgresql.org/docs/18/ddl-constraints.html), including why a referencing column should usually be indexed; [`ALTER TABLE`](https://www.postgresql.org/docs/18/sql-altertable.html): `NOT VALID`, `VALIDATE CONSTRAINT`, and that the owner may disable triggers; [`CREATE INDEX … CONCURRENTLY`](https://www.postgresql.org/docs/18/sql-createindex.html); [`GRANT`](https://www.postgresql.org/docs/18/sql-grant.html).
- [RFC 9562](https://www.rfc-editor.org/rfc/rfc9562): UUID version 7.
- [PostgreSQL wiki: Don't Do This](https://wiki.postgresql.org/wiki/Don%27t_Do_This): `timestamp` without time zone, `money`, and the rest.
- [Squawk](https://squawkhq.com/): the migration linter (D-047, D-050).
- [GitLab migration style guide](https://docs.gitlab.com/development/migration_style_guide/) and [batched background migrations](https://docs.gitlab.com/development/database/batched_background_migrations/).
- [Stripe: online migrations at scale](https://stripe.com/blog/online-migrations): the dual-write pattern behind expand, migrate, contract.
- [Use The Index, Luke: no offset](https://use-the-index-luke.com/no-offset): keyset pagination.
- [OWASP SQL injection prevention cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html): bound parameters, least privilege for the database account.
- [pgvector](https://github.com/pgvector/pgvector): exact search, HNSW and its build parameters.
- AWS RDS: [the master user's privileges](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.MasterAccounts.html) and [point-in-time restore](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html).
