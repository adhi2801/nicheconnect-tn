# Performance, measured

Numbers from `scripts/measure_performance.py`, not estimates. The quality bar
in `CLAUDE.md` section 7 says performance figures come from tools; this file
is where they live.

**Budgets** (`docs/standards/backend.md` section 6): p95 ≤ 300 ms for reads,
≤ 500 ms for writes, on seeded local data.

**Last measured: 24 December 2026, the UPI ID routes after D-246 (section "Added 24 December" below); before that, 19 to 20 December 2026, the direct-offer routes and the code purge after D-235 (section "Added 19 to 20 December" below); before that, 13 December 2026, every route after D-229 (section "Added 13 December" below); before that, 26 November 2026, the deal memo routes after audit C13 (section "Added 26 November" below); before that, **26 November 2026, item 84's admin read and correctable quarters (D-201)** (section "Added 26 November: the rate report's admin read and rebuild" below): 100 timings, 99 within budget, the one over the export job. Before that, **22 November 2026, item 84 after its independent review (D-201)** (section "Added 22 November: the rate report's archive reads no body" below): 98 timings, 97 within budget, the one over the export job. Before that, **20 November 2026, item 84 (D-200)** (section "Added 20 November: the quarterly city rate report" below): 98 timings, all 98 within budget. Before that, **12 November 2026, D-184 with `main` merged in** (section "Added 12 November: the deal domain's locks, measured again on a quiet database" below): 86 timings, 85 within budget, the one over the export job. On 11 November after D-184 (section "Added 11 November: the deal domain's locks" below): 84 timings, 83 within budget, on a machine loaded by another job's test run. Earlier the same day (section "Every route, 11 November" below): 83 timings, all 83 within budget. Before that, 6 November: 73 timings, 71 within budget. Before that, per section as dated:
30 September 2026 for creator search and reports (next
section); 26 September 2026 for everything else, on PostgreSQL 18.6 with pgvector 0.8.6
(D-049), seeded with 10 brands, 200 creators, 150 campaigns, 785
applications and 958 rate card packages. 100 runs per read. For writes: 30
whole deals, 5 bank bulk transfers of 25 rows, and 30 rounds of rate card
edits. All from one run, on a developer laptop under Docker Desktop for
Windows.

## Added 24 December: who may set a UPI ID (D-246)

Only the routes the change touches, 100 rounds each after 3 not counted, through the test client on a database of its own (the seed's 200 creators), on the development laptop under Docker Desktop for Windows. The 60-day and new logins belong to accounts given 3,000 session rows each, far more than one makes in a year of daily use. Only the refused new login reads them, in the check for an account's first login: an old enough login is let through before that query.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /me/step-up` for a UPI ID, login 60 days old | 37.2 | 81.3 | 500 | OK |
| `PUT /creators/me/upi`, login 60 days old | 50.1 | 99.9 | 500 | OK |
| `DELETE /creators/me/upi`, login 60 days old | 25.7 | 56.1 | 500 | OK |
| `POST /me/step-up`, the account's first login | 38.4 | 66.0 | 500 | OK |
| `PUT /creators/me/upi`, the account's first login | 54.2 | 127.8 | 500 | OK |
| `DELETE /creators/me/upi`, the account's first login | 25.0 | 53.3 | 500 | OK |
| `POST /me/step-up` refused, a new login | 26.0 | 46.7 | 500 | OK |

Slower than the 17 October figures below for the same routes (40.3 ms at p95 for the `PUT`); the laptop was running other work and no run of the old code was made beside it, so how much is the change is **not known**. `scripts/measure_performance.py` now times the `DELETE` too; its whole run did not finish in the 270 seconds given, so every other route's figures are the earlier ones.

## Added 13 December: the person's address, signed by the website's server (D-231, the outsider review's CO5)

`client_ip()` runs once per rate-limited request. Timed alone by `scripts/measure_client_ip.py` (20,000 calls a case, `time.perf_counter_ns`, the development laptop, 18 December 2026): **no signed header** (the phone apps, every direct call) p50 8.5 µs, p95 13.0 µs; **signed, first key** p50 46.0 µs, p95 76.8 µs; **signed, second key** (the slowest valid path: two HMAC-SHA256 computations) p50 51.1 µs, p95 86.9 µs. That is under 0.03 % of the 300 ms read budget, paid only by requests that carry the signed header (the website server's three session calls, or anyone sending one). No query or network call is added. The whole-route run (`scripts/measure_performance.py`, seeded local data, 18 December 2026): 111 of 112 within budget, among them `POST /auth/refresh` p95 27.4 ms, `POST /auth/logout-all` p95 40.5 ms and `POST /auth/admin/login` p95 62.6 ms; the one over is the data-export job (p95 662 ms against 500), over by the same before this change.

## Added 13 December: every request's body read first (D-229, the outsider review's CO6)

The new layer sits in front of every route, so every route was measured again: `scripts/measure_performance.py --runs 50` on `fix/body-deadline` (`main` at `6d554f6` plus the change), the shared local database, the same laptop under Docker Desktop for Windows. **111 of 112 timings within budget.** The slowest route is the bulk mark-paid of 25 rows, 279.6 ms p95 of its 500 ms. The one over is the background data-export job, 670.1 ms against 500 ms. It never passes through the HTTP layers, so this change cannot move it, and it was over before (686.4 ms on 6 November). It stays named in that section.

**The layer's own cost**, from `scripts/measure_body_deadline.py`: the layer alone, around an app that does nothing, 20,000 requests with a 2 KB body each. Four runs on 13 December 2026: **without it, p50 1.0 to 2.1 µs and p95 1.8 to 3.8 µs; with it, p50 7.7 to 12.9 µs and p95 15.1 to 20.4 µs**. That is at most about 20 µs a request, under 0.01% of the 300 ms read budget.

**Past capacity** (`scripts/load_test.py --overload`, 400 users spawned at 100 a second for 60 s, against uvicorn with 2 workers on this laptop, the shared seed), with the layer and without it (`main` at `6d554f6`), one after the other:

| | Requests | Turned away busy (503) | Failed otherwise | Recovered (`/readyz` within 5 s) |
|---|---|---|---|---|
| With D-229 | 6,618 | 1,699 (26%) | 241 | yes |
| Without (`main`) | 6,886 | 1,523 (22%) | 337 | yes |

The shedder still turns the excess away quickly, and the server recovers, with the layer in front of it. **Both runs fail the script's own check:** every "failed otherwise" is a 429 from `GET /creators/by-handle/{handle}`. That public route is limited per address, and the script sends every simulated person from one address. This is a fault in the script, not in D-229, and it was there before. Fixing it (an anonymous person per address, or that route's 429 counted as expected) is owed as its own change.

## Added 26 November: the deal memo routes, after audit C13 (D-202)

`scripts/measure_performance.py --runs 50 --deals 30` on the shared local database (151 campaigns, 788 applications, 203 creators, 958 packages), on `fix/c13-audit` with `main` merged in; the 30 deals are rolled back, as the script always does. **93 timings, all within budget.** The audit added a daily ceiling to the memo moves and a date check on create and edit. The shared database was not quiet, so these are upper bounds, and each write rests on 30 calls, so its p95 is close to its maximum.

| Route | p50 ms | p95 ms | max ms | Budget |
|---|---|---|---|---|
| `POST /deal-memos/for-application/{id}` | 29.8 | 49.0 | 76.8 | 500 |
| `PATCH /deal-memos/{id}` | 27.4 | 39.8 | 41.8 | 500 |
| `POST /deal-memos/{id}/send` | 32.4 | 43.1 | 53.3 | 500 |
| `GET /deal-memos/{id}/check (creator)` | 29.9 | 42.9 | 43.8 | 300 |
| `GET /deal-memos/{id}/check (brand)` | 32.5 | 68.7 | 154.7 | 300 |
| `POST /deal-memos/{id}/accept` | 33.0 | 55.3 | 56.0 | 500 |
| `POST /deal-memos/{id}/proof` | 34.8 | 58.1 | 61.2 | 500 |
| `POST /deal-memos/{id}/proof/{id}/approve` | 44.7 | 59.6 | 67.5 | 500 |
| `GET /deal-memos/{id}/calendar.ics` | 14.5 | 20.2 | 34.1 | 300 |
| `POST /deal-memos/{id}/payment/mark-paid` | 33.7 | 44.5 | 48.0 | 500 |
| `POST /deal-memos/{id}/payment/dispute` | 25.4 | 32.0 | 40.9 | 500 |
| `POST /deal-memos/{id}/payment/confirm` | 32.3 | 47.3 | 69.4 | 500 |
| `POST /deal-memos/{id}/drafts/uploads` | 24.6 | 37.2 | 64.9 | 500 |
| `POST /deal-memos/{id}/drafts (2 images)` | 94.9 | 127.6 | 135.0 | 500 |
| `GET /deal-memos/{id}/drafts` | 18.5 | 26.0 | 50.7 | 300 |
| `GET /deal-memos/{id}/drafts/{id}/files` | 18.9 | 30.1 | 64.0 | 300 |
| `POST /deal-memos/{id}/drafts/{id}/request-changes` | 42.8 | 66.4 | 83.6 | 500 |
| `POST /deal-memos/{id}/drafts/{id}/approve` | 42.9 | 76.2 | 86.2 | 500 |

**Not measured:** the memo's decline, cancel and change-request moves, which the script does not drive; each passes through the same lock as the accept above.

## Added 26 November: the rate report's admin read and rebuild (item 84, D-201)

On `feature/city-rate-report`, `scripts/measure_performance.py --runs 50` (30 whole deals for the writes), against the branch's own database (`nc_item84`: 150 campaigns, 785 applications, 200 creators, 958 packages), everything rolled back, each stored report carrying 20 cities as on 22 November. Two routes are new: an admin's read of a report in any state, its body and an admin log entry included, timed before each publish; and the rebuild of each withdrawn quarter under a raised method version, whose request builds the report over every seeded creator (agreed fees off, as the setting stands) and logs it. Publishing, withdrawing and the public read now pick the quarter's newest version (`ORDER BY method_version DESC LIMIT 1`, or standing before withdrawn), so they are measured again. **100 timings, 99 within budget**: the export job over, as on 12 and 22 November (713.0 ms p95; untouched by this change).

| Route | p50 ms | p95 ms | max ms | Budget |
|---|---|---|---|---|
| `GET /admin/rate-reports/{quarter}` (new) | 30.7 | 39.3 | 39.7 | 300 |
| `POST /admin/rate-reports/{quarter}/rebuild` (new) | 83.5 | 101.8 | 112.8 | 500 |
| `POST /admin/rate-reports/{quarter}/publish` | 23.7 | 32.3 | 38.0 | 500 |
| `POST /admin/rate-reports/{quarter}/withdraw` | 23.7 | 37.4 | 38.1 | 500 |
| `GET /rate-reports/{quarter}` | 18.1 | 25.9 | 28.4 | 300 |
| `GET /rate-reports` (the archive) | 13.4 | 19.6 | 21.7 | 300 |
| The daily job's build of one report | 27.2 | 75.0 | 76.8 | 30,000 (a job's run) |

The rebuild is the slowest because it is a whole build inside a request; at a fifth of its budget it needs no job of its own. The admin read is a fixed number of queries whatever the body's size (`test_an_admin_read_costs_a_fixed_number_of_queries`).

## Added 22 November: the rate report's archive reads no body (item 84, D-201)

On `feature/city-rate-report`, `scripts/measure_performance.py --runs 50` (30 whole deals for the writes), against the branch's own database (`nc_item84`: 150 campaigns, 785 applications, 200 creators, 958 packages), everything rolled back. The script now stores each measured report with **20 cities** (the seeded cities repeated under new names, `REPORT_CITIES`), the size of a real quarter's report, so the reads carry a realistic body; the 20 November figures were taken on a body of the seeded cities alone. Two runs, the same morning, the code differing only in the archive's query: before, it selected every column, the JSONB body of up to 100 reports included; after, only the summary's columns (`load_only`, a body read raising rather than querying), proven by `test_the_archive_never_reads_a_report_s_body`. **98 timings each run, 97 within budget**: the export job over, as on 12 November (519.6 ms before, 578.7 ms after; untouched by this change).

| Route | p95 before ms | p95 after ms | Budget |
|---|---|---|---|
| `GET /rate-reports` (the archive) | 90.2 | 18.3 | 300 |
| `GET /rate-reports/{quarter}` | 22.1 | 25.6 | 300 |
| `POST /admin/rate-reports/{quarter}/publish` | 43.6 | 31.0 | 500 |
| `POST /admin/rate-reports/{quarter}/withdraw` | 35.1 | 52.6 | 500 |
| The daily job's build of one report | 63.9 | 70.6 | 30,000 (a job's run) |

Only the archive's query changed; the other rows moved within run-to-run noise on a laptop.

## Added 20 November: the quarterly city rate report (item 84, D-200)

On `feature/city-rate-report`, `scripts/measure_performance.py --runs 50` (30 whole deals for the writes), against a database of its own on the same server (`nc_item84`, freshly migrated and seeded: 150 campaigns, 785 applications, 200 creators, 958 packages). The report is built 30 times over every seeded creator with agreed fees switched on (the heavier build), published, read and withdrawn, all inside the writes' rolled-back transaction. **98 timings, all 98 within budget**; the export job, over its budget on 12 November, measured 480.2 ms p95 this run.

| Route | p50 ms | p95 ms | max ms | Budget |
|---|---|---|---|---|
| `GET /rate-reports/{quarter}` | 11.0 | 15.2 | 17.4 | 300 |
| `GET /rate-reports` | 22.1 | 30.9 | 32.8 | 300 |
| `POST /admin/rate-reports/{quarter}/publish` | 17.6 | 22.0 | 31.0 | 500 |
| `POST /admin/rate-reports/{quarter}/withdraw` | 18.4 | 23.2 | 60.5 | 500 |
| The daily job's build of one report (four queries) | 16.6 | 29.5 | 34.3 | 30,000 (a job's run) |

A report read is one query by its unique quarter (`test_a_report_read_costs_one_query`); the archive costs the same queries however many reports (`test_the_archive_costs_the_same_queries_however_long`); the build is four queries for one city or three (`test_the_build_costs_the_same_queries_for_one_city_or_three`). The seeded data has few cities with five published creators, so the build's time at 20 cities is not measured; its query count does not grow with them.

## Added 3 December: the hourly job's purge of old login codes (D-207, "purge after 24 h" and its addendum)

Since `9dcbfc3` (29 November) no withdrawal, stop, expiry or erasure deletes a code; and since the addendum of 3 December the hourly direct-offer job deletes, in one statement, up to 1,000 login codes older than 24 hours of every number no account holds, oldest first, whether or not an offer waits (`auth.service.forget_old_codes_of_unheld_numbers`). Measured on 3 December 2026 on `feature/direct-offers` (the application code of `2da19bc`; the purge phase as committed with this section), PostgreSQL 18.6 in the local container, Python 3.14.10, the same laptop, by the script's own purge phase (`measure_code_purge`, added for item 149's second review, finding 3):

```
uv run python scripts/measure_performance.py --purge-only --explain
```

against the worktree's own database (`nc_direct_offers`, empty of seeded rows; the phase needs none). Inside one transaction rolled back at the end (the database left with no row it did not have: `account` and `otp_challenge` counted 0 and 0 after the run, as before it), 2,000 made-up numbers get a brand account each and 3 codes apiece, aged 0 to 48 hours, and 11,000 numbers no account holds 4 codes each, 50,000 `otp_challenge` rows in all, then `ANALYZE`; each case is its own savepoint. Each of 30 runs a case is timed with `time.perf_counter` inside a savepoint rolled back after it, so every run meets the same rows: the whole job (`expire_and_erase`), then the purge statement alone, each run checked to delete exactly 1,000. The job's commit is a savepoint's release here, not a real commit. The direct-offer tables were empty, so the job's other two statements found nothing. Without `--purge-only`, the same phase runs after every route (`--purge-codes 0` skips it).

| Case | Codes past 24 h on numbers no account holds | Deleted per run | The whole job (`expire_and_erase`), p50 / p95 / max ms | The purge statement alone, p50 / p95 / max ms | Runs |
|---|---|---|---|---|---|
| A backlog: unheld codes aged 0 to 48 hours | 22,003 | 1,000 | 29.3 / 38.0 / 63.3 | 26.8 / 39.9 / 40.0 | 30 |
| Near steady: unheld codes aged 0 to 25 hours | 1,803 | 1,000 | 26.2 / 41.7 / 46.6 | 23.7 / 41.2 / 57.4 | 30 |

The statement, as the script captures it from the driver: `DELETE FROM otp_challenge WHERE otp_challenge.id IN (SELECT otp_challenge.id FROM otp_challenge WHERE otp_challenge.created_at <= %(created_at_1)s::TIMESTAMP WITH TIME ZONE AND NOT (EXISTS (SELECT * FROM account WHERE account.phone = otp_challenge.phone)) ORDER BY otp_challenge.created_at LIMIT %(param_1)s::INTEGER FOR UPDATE SKIP LOCKED) RETURNING otp_challenge.id`. Its plan in the backlog case, `EXPLAIN (ANALYZE, BUFFERS)` from the same run, abridged to the nodes and their buffers:

```
Delete on otp_challenge  (actual time=29.068..50.858 rows=1000)            Buffers: shared hit=4949
  ->  Hash Semi Join  (Hash Cond: otp_challenge.id = "ANY_subquery".id)     Buffers: shared hit=2949
        ->  Seq Scan on otp_challenge  (rows=50000)                         Buffers: shared hit=962
        ->  Hash -> Subquery Scan -> Limit (rows=1000)
              ->  LockRows -> Sort (Sort Key: created_at; quicksort 1800kB)  Buffers: shared hit=1987
                    ->  Hash Anti Join (Hash Cond: otp_challenge_1.phone = account.phone)  rows=22003
                          ->  Seq Scan on otp_challenge otp_challenge_1 (Filter: created_at <= cut-off; rows=24944, removed 25056)  Buffers: shared hit=962
                          ->  Hash -> Seq Scan on account (rows=2000)       Buffers: shared hit=25
Planning Time: 0.257 ms    Execution Time: 51.007 ms
```

Thirty runs a case make each p95 close to its maximum. The first figures for this section, earlier on 3 December, came from a measuring script kept outside the repository (backlog: job 26.7 / 39.0 / 48.5, statement 23.7 / 44.7 / 72.6; near steady: job 21.7 / 28.5 / 32.1, statement 18.3 / 26.0 / 73.8 ms); the numbers above, from the committed phase, replace them, and agree within the noise of a laptop.

A job has no latency budget; at 50,000 codes a run costs tens of milliseconds, every page from the cache. The plan reads the whole table twice (the cut-off by a sequential scan, then the semi join by id), so its cost grows with the table, not with the 1,000 it deletes. No index was added (an index is an approval gate); none is needed at this size. What decides when one is: the codes of numbers an account holds are never deleted by this job, so the table grows with every login, and it is that growth, not the abandoned sign-ups, that would make an index on `created_at` worth proposing.

## Added 19 to 20 December: a direct offer's codes under limits of their own (D-235)

The routes on the code of the first review's fixes (19 December 2026), `scripts/measure_performance.py` on seeded data, local Postgres 18: asking for a code now also counts the offer's life and the creator's day, takes the creator's codes lock and records the code (3 more statements); accepting reads the offer's latest code under the phone's lock.

| Route | p50 ms | p95 ms | max ms | Budget | Samples |
|---|---|---|---|---|---|
| `POST /direct-offers` | 35.1 | 54.7 | 64.6 | 500 | 90 |
| `GET /direct-offers` | 21.6 | 56.8 | 57.0 | 300 | 30 |
| `GET /direct-offers/{id}` | 21.5 | 60.9 | 75.6 | 300 | 30 |
| `GET /direct-offer-link` | 23.9 | 30.4 | 79.6 | 300 | 30 |
| `POST /auth/direct-offer-link/code` | 38.0 | 45.4 | 46.6 | 500 | 30 |
| `POST /auth/direct-offer-link/accept` | 88.4 | 108.2 | 110.6 | 500 | 30 |
| `POST /direct-offers/{id}/withdraw` | 28.2 | 71.8 | 108.3 | 500 | 30 |
| `POST /direct-offer-link/stop` | 20.3 | 39.8 | 40.5 | 500 | 30 |

The code purge, whose statement gained an `OR` (a direct offer's code goes after 24 hours whoever holds the number), re-measured on 20 December 2026 with offer codes in the data (`--purge-only`; a third of the held numbers' codes are offer codes): 50,000 codes, 1,000 deleted a run; backlog (22,958 past 24 hours) whole job p95 117.7 ms, statement 105.5 ms; near steady (2,785 past) whole job 74.3 ms, statement 67.9 ms. A job has no latency budget; these are under the 30,000 ms bar the script uses. Still over, in the routes' run of 19 December 2026 above: one data export built (p95 700.1 ms against 500), over before D-235 too; D-235 changed only a text of the export.

## Added 29 November: direct offers after their third review (D-207)

On `feature/direct-offers`, the code of `de7f49b` (a stop erasing every term and ending every waiting offer, one `ORDER BY id FOR UPDATE` for its rows, the code reading its offer again under a shared lock, a blocked number refused at accept, the number's codes purged when an offer ends), `scripts/measure_performance.py --runs 50 --deals 30`, against a database of its own on the test server (`nicheconnect_perf` on port 5434, migrated to head and seeded with `scripts/seed_dev_data.py --reset`: 150 campaigns, 785 applications, 200 creators, 958 packages), the same laptop, nothing else running against that server. The script's direct-offer phase is unchanged (above, 19 November): each round sends three offers, opens the first, asks its code and accepts it, withdraws the second (now also purging its number's codes) and stops the third (now erasing every term and purging). **108 timings, all within budget**, the export job included this time (406.8 ms p95).

| Route | p50 ms | p95 ms | max ms | Budget | Samples |
|---|---|---|---|---|---|
| `POST /direct-offers` | 18.5 | 33.8 | 147.3 | 500 | 90 |
| `GET /direct-offers` | 11.6 | 17.8 | 18.4 | 300 | 30 |
| `GET /direct-offers/{id}` | 10.9 | 14.7 | 16.7 | 300 | 30 |
| `GET /direct-offer-link` | 12.5 | 17.3 | 17.5 | 300 | 30 |
| `POST /auth/direct-offer-link/code` (now also the offer's row, shared, read again) | 16.4 | 25.6 | 26.7 | 500 | 30 |
| `POST /auth/direct-offer-link/accept` (now also the block check) | 40.0 | 86.9 | 87.8 | 500 | 30 |
| `POST /direct-offers/{id}/withdraw` (now also purging the number's codes) | 16.2 | 26.3 | 27.8 | 500 | 30 |
| `POST /direct-offer-link/stop` (one locking statement, every term erased, codes purged) | 12.1 | 19.8 | 22.6 | 500 | 30 |
| The hourly job, one run over the rounds' offers (now selecting, then updating, then purging) | 5.1 (one run) | | | none (a job) | 1 |

Every maximum is under D-179's 99th-percentile bars. The send's 147.3 ms maximum is one sample of its 90 (p95 33.8). Each new statement is bounded: the stop is one locking `SELECT` however many offers it ends. **Corrected 3 December 2026:** this run measured the code of `de7f49b`, in which a withdrawal and a stop also deleted the number's codes, one `DELETE` by number; `9dcbfc3` removed that the same day ("purge after 24 h"), so the withdraw and stop rows above include a statement those routes no longer run, and the purge is now the hourly job's, measured above (3 December). Thirty samples a route make each p95 close to its maximum; the verdict holds with room. The one-off database was dropped after the run; the shared local database was never used.

## Added 19 November: direct offers (D-189)

On `feature/direct-offers` at `ee2c088` (the independent review's fixes, `main` merged in), `scripts/measure_performance.py --runs 50` (30 rounds for the writes), against a database of its own (`nicheconnect_direct`: 150 campaigns, 785 applications, 200 creators, 958 packages), the same laptop, the database server with no other active query when the run began. The routes measured on 12 November came out alike (a memo's acceptance 48.2 ms p95 then, 46.4 now; an edit 46.6 then, 32.6 now). The script's phase for this change (`measure_direct_offers`): each round a seeded creator sends three offers to new numbers and reads its list and one offer; the first link is opened, its code asked for and the offer accepted; the second is withdrawn, the third stopped at its link; then the hourly job once. The switch is turned on, the link page's placeholder replaced by marked measuring text and a measuring name given for the code's template (the fake sender sends nothing), for the run only; everything is rolled back. **101 timings, 100 within budget**; the one over is the export job (756.9 ms p95), not on this change's path and nobody's request, over as on every run since 11 November.

| Route | p50 ms | p95 ms | max ms | Budget | Samples |
|---|---|---|---|---|---|
| `POST /direct-offers` (now reading the number's week for both ceilings, under its lock) | 22.7 | 30.9 | 34.4 | 500 | 90 |
| `GET /direct-offers` | 15.1 | 23.5 | 32.3 | 300 | 30 |
| `GET /direct-offers/{id}` | 14.5 | 24.3 | 30.1 | 300 | 30 |
| `GET /direct-offer-link` | 16.1 | 23.4 | 27.9 | 300 | 30 |
| `POST /auth/direct-offer-link/code` | 23.7 | 30.3 | 59.2 | 500 | 30 |
| `POST /auth/direct-offer-link/accept` (account, profile, hidden campaign and application, memo, two sealed entries, a notice and a login, one transaction) | 54.1 | 74.8 | 109.3 | 500 | 30 |
| `POST /direct-offers/{id}/withdraw` | 19.3 | 25.5 | 28.5 | 500 | 30 |
| `POST /direct-offer-link/stop` (now taking the number's lock, and erasing the terms) | 13.7 | 18.6 | 21.0 | 500 | 30 |
| The hourly job, one run over the round's 90 offers | 11.3 (one run) | | | none (a job) | 1 |

Every maximum here is under D-179's 99th-percentile bars (800 ms for reads, 1,200 ms for writes). The creator's list is one query whatever its length (`tests/modules/deal_memo/test_direct_offer_api.py::test_a_long_page_costs_the_queries_a_short_one_does`), and a link read after its first opening is the one query that finds it (`test_a_later_reading_writes_nothing`). Thirty samples a route make each p95 close to its maximum; the budget verdict holds with room. The 18 November run, on a loaded laptop, measured these routes two to five times slower (the acceptance 234.5 ms p95), as it did the old ones.

## Added 12 November: the deal domain's locks, measured again on a quiet database (D-184)

On `fix/deal-domain-audits` with `main` merged in (items 133 and the seven updates of D-183), `scripts/measure_performance.py --runs 100` (30 whole deals for the writes, 5 bulk transfers of 25 rows), against a database of its own on the same server (`nicheconnect_deal`, freshly migrated and seeded: 150 campaigns, 785 applications, 200 creators, 958 packages), so no other job's tests shared its tables. The server's other database was sampled every 20 seconds through the run: no active query in any of the 12 samples. **86 timings, 85 within budget.**

| Route | p50 ms | p95 ms | max ms | Budget |
|---|---|---|---|---|
| `POST /brands/me/payments/mark-paid` (25 rows) | 226.5 | 251.0 | 251.0 | 500 |
| `PATCH /deal-memos/{id}` | 32.6 | 46.6 | 56.7 | 500 |
| `POST /deal-memos/{id}/send` | 38.6 | 87.2 | 97.9 | 500 |
| `POST /deal-memos/{id}/accept` | 39.5 | 48.2 | 49.2 | 500 |
| `POST /deal-memos/{id}/payment/mark-paid` | 37.7 | 67.2 | 84.3 | 500 |
| `POST .../payment/dispute/entries` | 30.1 | 36.4 | 38.7 | 500 |
| `GET /deal-memos/{id}/check` (creator; brand) | 35.0; 37.6 | 43.4; 49.0 | 62.1; 51.5 | 300 |

The bulk mark-paid of 25 rows: **251.0 ms p95, inside its 500 ms budget**, where the old per-row code measured 971.3 ms p95 the same morning (on `fix/c11-applications`, which carries `main`'s bulk code, against the shared database: a different database and run, so the comparison is indicative; the statement counts are the exact one: 16 counted by the test whatever the size, 14 in production once the test harness's SAVEPOINT and its release are taken out, against 18 a row before; one of the 14 is the payments' UPDATE, sent once with every row's values, which the database still runs once a row). Its five samples make its p95 its maximum. **Over budget, not on this change's path:** the export job, 529.4 ms p95, which nobody waits on in a request (D-111); it stays watched.

## Added 11 November: the deal domain's locks (D-184, parts of audits C13, C14, C16, C17)

On `fix/deal-domain-audits`, `scripts/measure_performance.py --runs 50 --deals 30`, the same seeded data (151 campaigns, 788 applications, 203 creators, 958 packages). **84 timings, 83 within budget.** `PATCH /deal-memos/{id}` was added to the script by this change, which touched it without its being measured.

**Said plainly: the laptop was loaded.** Another job's test suite was running against the same database throughout, and routes this change does not touch read two to three times slower than in the run earlier the same day (`PATCH /campaigns/{id}` 90.2 ms p95 against 36.9). So the figures below are upper bounds, good for the budget verdict, poor for before-and-after comparison. The statement counts are the comparison that does not move with load.

| Route | p50 ms | p95 ms | max ms | Budget | Statements, before and after (counted) |
|---|---|---|---|---|---|
| `POST /brands/me/payments/mark-paid` (25 rows) | 253.7 | 413.6 | 413.6 | 500 | 18 a row (42 for 2 rows, 114 for 6) before; **16 whatever the size** after, as the test counts them (14 in production: two are the harness's SAVEPOINT and its release; the payments' UPDATE is one executemany the database runs once a row) |
| `PATCH /deal-memos/{id}` (the memo locked and read again first) | 40.7 | 55.4 | 65.5 | 500 | 13 before, 15 after |
| `POST /deal-memos/{id}/send` (the whole memo read again under the lock) | 49.1 | 66.2 | 75.5 | 500 | 20 before, 21 after |
| `POST /deal-memos/{id}/accept` (likewise) | 46.9 | 67.4 | 144.1 | 500 | 21 before, 22 after |
| `POST /deal-memos/{id}/payment/mark-paid` (the shared rule, `_mark`) | 49.0 | 68.2 | 105.7 | 500 | unchanged |
| `POST .../payment/dispute/entries` | 39.5 | 68.4 | 69.5 | 500 | unchanged |

The bulk figure rests on 5 calls, so its p95 is close to its maximum; it no longer opens a savepoint a row, which is what made this harness read it high before (14 October, below). Its count is proven by `test_a_long_batch_costs_the_same_queries_as_a_short_one`, seen failing on the old code.

**Over budget, and not on this change's path:** the job building one busy account's data export, 1001.7 ms p95 (422.3 earlier the same day, 686.4 on 6 November). Nobody waits on it in a request (D-111), this change does not touch it, and its swing tracks the load; it stays watched, as before.

## Added 11 November: the pre-deal check (item 133, D-182)

On `feature/pre-deal-check` at `1438e97` (`d00e90d`'s code with `main` merged in; the check's code unchanged since), the whole script, 50 runs per read and 30 whole deals for the writes, same seeded data and laptop. The check is timed inside the deal phase, as the calendar file is, because the seeded data has no sent memo: each side reads it once a deal, the moment it is for (the memo sent, not yet answered), and every deal the run makes lengthens both sides' history, so the 30 samples run from no earlier deal to 29.

| Route | p50 ms | p95 ms | max ms | Budget |
|---|---|---|---|---|
| `GET /deal-memos/{id}/check` (the creator reading) | 44.3 | 57.1 | 62.6 | 300 |
| `GET /deal-memos/{id}/check` (the brand reading) | 46.9 | 65.6 | 84.0 | 300 |

Queries, counted by `tests/modules/deal_memo/test_deal_check_api.py` and printed in this session: 16 for the creator and 20 for the brand (its team check included) with one earlier deal or five, and with two channels and two connected accounts as with one; 11 and 15 with none; at most two more when a deal has a draft review. **85 timings in the run, 83 within budget.** The two over are the ones over on 6 November, which this change does not touch: the bulk mark-paid of 25 rows at 699.3 ms and the export job at 735.2 ms; the note on the bulk figure below still applies. The worst single read was 1,160 ms (`GET /campaigns/discover`, its p95 130.9): two other jobs shared this laptop's database during the run, so every figure here may carry their load; none was re-measured on a quiet machine. An earlier run of the same code by the session that built it, before `main` was merged, gave the check 50.9 and 44.4 ms p95. 30 samples a side, so the 99th percentile cannot be told apart from the maximum: at most 84.0 ms, against D-179's 800.

## Every route, 11 November (D-174 to D-177, audits C5 to C10)

On `feature/session-lifetime` at `59c2bf4`, 50 runs per read, 30 whole deals for the writes, same seeded data and laptop as below. **83 timings, all within budget.** Ten were added to the script by this change, which had touched them without measuring them (`CLAUDE.md` section 6, step 6):

| Route | p50 ms | p95 ms | max ms | Budget |
|---|---|---|---|---|
| `POST /auth/refresh` (the login's limit and any waiting change read on each) | 16.6 | 20.9 | 21.3 | 500 |
| `PATCH /campaigns/{id}` (the row locked first) | 25.5 | 36.9 | 56.1 | 500 |
| `POST /me/deletion` (with its code; records who asked) | 30.2 | 36.8 | 43.5 | 500 |
| `DELETE /me/deletion` | 13.1 | 16.5 | 16.8 | 500 |
| `GET /creators/{id}/delivery-record` (through the block check) | 15.0 | 19.4 | 20.7 | 300 |
| `GET /creators/{id}/response-times` | 14.9 | 20.4 | 68.4 | 300 |
| `GET /creators/{id}/feedback` | 17.7 | 22.6 | 25.2 | 300 |
| `GET /brands/{id}/reliability` (through the block check) | 16.2 | 19.4 | 19.8 | 300 |
| `GET /brands/{id}/response-times` | 13.2 | 20.9 | 59.5 | 300 |
| `GET /brands/{id}/feedback` | 16.0 | 20.5 | 22.2 | 300 |

Routes already in the script that this change touched: `GET /campaigns/{id}` 23.0 ms p95 (6 queries cold, before and after), `GET /creators/{id}/media-kit` 24.0, `PATCH /creators/me/packages/{id}` 17.9, `PUT /creators/me/channels/{platform}` 17.9, both phone changes 35.1 and 27.9.

The two over budget on 6 November came in under it this time: the bulk mark-paid of 25 rows at 443.6 ms (743.8 then) and the export job at 422.3 ms (686.4 then). Nothing in this change touched either, so the difference is the laptop's load between runs, not a fix: both stay watched, and the bulk figure's note below (savepoints piling up in one rolled-back transaction) still applies.

## Added 4 November: a brand's team (item 13 piece 2, D-148, D-150)

Timed in-process on the seeded database (10 brands, 200 creators), inside one rolled-back transaction, on a laptop under memory pressure (other apps running); the script was scratch, not kept. The worst cases on purpose: a brand with a full team of 20 campaign managers, so an application makes one notice and 20 copies; a hand-over moving 30 blocks.

| Route | p50 ms | p95 ms | Budget | Runs |
|---|---|---|---|---|
| `GET /deal-memos/{memo_id}/record`, a member's act named | 28.1 | 53.3 | 300 | 100 |
| `POST /campaigns/{campaign_id}/applications`, 20 members told | 56.0 | 88.9 | 500 | 30 |
| `POST /me/blocks`, by a campaign manager | 45.8 | 66.9 | 500 | 30 |
| `POST /brands/me/team/ownership`, 30 blocks moved | 57.0 | 102.7 | 500 | 30 |

The notifications list names every member on a page in one query, whatever the page holds (`test_naming_members_costs_no_query_per_notice`).

**Measured again the same day, after D-151** (creators told of a hand-over; every fan-out written as one statement, `notifications.record_many`), the same way, with each brand handed over holding 5 unfinished deals with 5 creators:

| Route | p50 ms | p95 ms | Budget | Runs |
|---|---|---|---|---|
| `GET /deal-memos/{memo_id}/record`, a member's act named | 18.6 | 35.0 | 300 | 100 |
| `POST /campaigns/{campaign_id}/applications`, 20 members told | 81.0 | 93.8 | 500 | 30 |
| `POST /me/blocks`, by a campaign manager | 23.3 | 38.0 | 500 | 30 |
| `POST /brands/me/team/ownership`, 30 blocks moved, 5 creators told | 130.6 | 183.4 | 500 | 30 |

**Since D-251 (27 December 2026) a hand-over is an offer, then an acceptance**, so the two hand-over rows above are of a route that no longer does that work. Measured 27 December 2026 through the test client, 30 brands, 20 of them with 2 agreed deals:

| Route | p50 ms | p95 ms | Budget | Runs |
|---|---|---|---|---|
| `POST /brands/me/team/ownership`, the offer | 45.9 | 54.2 | 500 | 30 |
| `GET /me/brand-offers`, one offer | 20.0 | 31.4 | 300 | 90 |
| `POST /me/brand-offers/{brand_offer_id}/accept` | 110.1 | 146.3 | 500 | 30 |

A hand-over now works out every one of the brand's deals' stages to find the unfinished ones (`deal_memo.unfinished`, four queries at most), the bulk of its extra time; still under half its budget. Statement counts prove neither fan-out grows with its size (`test_many_creators_told_cost_no_query_each`, `test_copying_to_a_whole_team_costs_no_statement_per_member`).

## Added 24 October: Passports search engines can read (D-121)

Timed in-process on the seeded database (94 published Passports), indexing on, 100 runs each, nothing written; the script was scratch, not kept: `GET /creators/indexable?limit=100` 11.1 ms p50, 14.9 p95; `GET /creators/by-handle/{handle}` with its structured data 12.6 p50, 16.6 p95. Budget 300. One query a page, measured by `tests/modules/passport/test_findable_passports_api.py`.

## Added 24 October: look-alike brand names (D-118)

`scripts/measure_performance.py --runs 50 --deals 10` on the seeded database (10 brands, 200 creators, 150 campaigns), every campaign read now carrying each brand's look-alike flag: `GET /campaigns/discover` 84.8 ms p95 (its first run, a cold start, peaked at 463.7), with a city and niche 40.9, `GET /campaigns/{id}` 25.1; every route within budget. The flags cost one query a page, measured by `tests/modules/campaigns/test_brand_name_flag_api.py`. **Not measured:** with thousands of verified brands, which every page reads (`docs/ARCHITECTURE_SCALE.md` S10).

## Added 24 October: where you are logged in (D-114)

Timed in-process against the seeded database (10 brands, 200 creators), one seeded creator with 10 live sessions, 100 runs per read and 40 ends, inside one rolled-back transaction, on a laptop; the script was scratch, not kept:

| Route | p50 ms | p95 ms | Budget |
| --- | --- | --- | --- |
| `GET /auth/me`, a token without `sid` (as before D-114) | 6.9 | 17.8 | 300 |
| `GET /auth/me`, a token with `sid`, its session checked | 8.9 | 16.7 | 300 |
| `GET /me/sessions`, 10 live | 14.1 | 20.4 | 300 |
| `GET /me/attention`, 9 new sign-ins | 24.5 | 45.7 | 300 |
| `POST /me/step-up`, `end_session` | 19.2 | 23.0 | 500 |
| `DELETE /me/sessions/{id}`, another, with its code | 21.7 | 27.8 | 500 |

The session check on every request costs about 2 ms at the median and nothing measurable at p95. Its plan (`EXPLAIN ANALYZE`, a session row for every seeded account): an index scan on `ix_auth_session_account_id`, 0.049 ms. Every renewal adds a row, so an account's rows grow by about 96 a day per device in use until retention exists: to be re-measured as they grow. `scripts/measure_performance.py --runs 50 --deals 30` afterwards: every route within budget (its tokens carry no `sid`, so it times everything else, not the check). **Not measured:** the login routes with a `device`, which only store two more columns.

## Added 18 October: passkeys (D-113)

Timed in-process against the test database with real signatures from `tests/passkeys.py`, 50 rounds (8 for adding a later key, which stops at the cap of 10), on a laptop; the script was scratch, not kept:

| Route | p50 ms | p95 ms | Budget |
| --- | --- | --- | --- |
| `POST /auth/passkey/options` | 12.3 | 20.1 | 500 |
| `POST /auth/passkey/login` | 18.7 | 32.7 | 500 |
| `GET /me/passkeys` | 10.6 | 17.0 | 300 |
| `POST /me/step-up`, answered with passkey options | 17.8 | 27.1 | 500 |
| `POST /me/step-up/passkey`, the grant | 20.2 | 33.8 | 500 |
| `POST /me/passkeys/options` | 15.2 | 17.6 | 500 |
| `POST /me/passkeys`, a later key | 29.4 | 36.9 | 500 |

All well within budget; the signature check costs a few milliseconds. Two runs of `scripts/measure_performance.py --runs 50 --deals 30` afterwards: every route within budget in the first (`POST /me/step-up` 28.1 ms p95, `POST /me/phone-change` 47.9); in the second, the bulk mark-paid (25 rows) read 632.2 ms against 343.3 in the first. That is the 5-call rolled-back harness edge described below, not this change, which adds no query to that path; its committed measure stays 336.8 ms. **Not measured:** the reset job, which runs only for accounts with a reset due.

## Added 18 October: the bulk mark-paid, committed (D-112)

The bulk mark-paid (25 rows) has read near or over its 500 ms budget in this harness since 30 September, each figure resting on 5 calls inside one rolled-back transaction (14 October, below). Measured as production runs it, in a throwaway database (`nicheconnect_bench`, migrated and seeded, then dropped), every request committing through the app's own session, 12 rounds of 25 approved deals: **293.3 ms p50, 336.8 ms p95, 381.8 ms max**. Within budget, with 163 ms to spare: the harness figure was its savepoint chain. **Closed: the write to watch.** Re-measure it the same way if the 25-row limit changes.

## Added 18 October: the data export in the background (D-111)

The export that measured over its budget (below, 17 October) is no longer built in a request. Three runs of `scripts/measure_performance.py --runs 50 --deals 30` on freshly seeded data, the first before `ANALYZE` had run, on a laptop:

| Step | p95 ms (three runs) | Budget | Verdict |
| --- | --- | --- | --- |
| `POST /me/exports`, with its code | 26.0, 22.6, 24.1 | 500 | OK |
| `POST /me/exports/{id}/download`, with its code | 22.7, 28.3, 22.8 | 500 | OK |
| The job building one busy account's file | 335.8, 315.1, 303.8 | none a person waits on; 500 as a guide | OK |

So the person waits about 25 ms each way, and the build's cost, which still grows with an account's history, is paid in the background. **Closed: the export over budget.** In the first run, before `ANALYZE`, the bulk mark-paid (25 rows) read 605.1 ms p95; after it 466.7 and 463.9: the harness edge described on 14 October, not on this path.

## Added 18 October: a lost current number (D-110)

Same run of `scripts/measure_performance.py --runs 50 --deals 30`, on a laptop: `POST /me/phone-change/without-current-number` **24.3 ms p50, 32.0 ms p95** (budget 500); with both numbers 34.9 ms p95; the job making one change 12.4 ms p95. The job now also reads every change made without the current number each minute, one indexed query per change for its logins; such changes are rare.

## Added 18 October: the login's age in every token (D-109)

`POST /auth/refresh` now reads the login's time from its session family (one indexed query). Timed with a rolled-back script over a 100-long rotation chain, on a laptop: **12.7 ms p50, 16.0 ms p95** after, against 14.5 and 21.5 ms before on the same machine minutes earlier, so no measurable cost. Re-run `scripts/measure_performance.py --runs 50 --deals 30` after the change: `POST /me/phone-change` 39.9 ms p95, `PUT /creators/me/upi` 42.9, `POST /me/step-up` 38.3, all within budget; the export 386.2 ms, still over (its own fix, the background export, is next).

## Added 17 October: changing the phone number (item 80, D-108)

Measured with `scripts/measure_performance.py --runs 50 --deals 30` on the seeded data, on a laptop, as the database owner, one run: 30 changes, each with a step-up code from the current number and a login code from the new one, read back and cancelled; then 30 runs of the job, each making one due change on an account made for it. The phones' send caps and the limiter are lifted for the run, as for item 82; they are not what is measured.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /me/phone-change`, with both codes | 27.3 | 31.5 | 500 | OK |
| `GET /me/phone-change` | 9.4 | 11.1 | 300 | OK |
| `DELETE /me/phone-change` | 12.1 | 14.0 | 500 | OK |
| The job, one run making one change | 9.2 | 12.4 | 500 | OK |
| `POST /me/step-up` (its `change_phone` asks now among them) | 16.7 | 22.4 | 500 | OK |

The change is one request a person waits on, with a fixed number of queries: both phones' locks, the waiting row, the new number's code and its caps, the current number's code and its caps, the account check, the upsert and the notification. The job's run makes each change in its own transaction; at 50 a minute (`MAX_CHANGES_PER_RUN`) a minute's run would take about 0.6 s at these figures. The same run measured the export at 316.9 ms p95, still over its 300 ms budget for the reason given below (a very busy account's rows, not the code); its follow-up is still owed.

## Added 17 October: the second check before risky changes (item 82, D-107)

Measured with `scripts/measure_performance.py --runs 50 --deals 30` on the seeded data, on a laptop, as the database owner: 30 rounds, each asking for a code and spending it. The phone's send caps are lifted for the run, as the limiter is, since they are not what is measured.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /me/step-up` | 22.3 | 29.3 | 500 | OK |
| `PUT /creators/me/upi`, with its code | 31.0 | 40.3 | 500 | OK |
| `GET /creators/me/upi` | 15.0 | 21.4 | 300 | OK |
| `DELETE /creators/me/upi/waiting` | 19.1 | 27.5 | 500 | OK |
| `POST /auth/logout-all`, with its code | 24.4 | 29.4 | 500 | OK |
| `GET /me/export`, with its code | 264.5 | 394.4 | 300 | **Over** |

**The export is over its budget, and not because of the code.** It had never been measured before. Timed apart, on the same seeded creator in a rolled-back transaction, spending the code (lock, check, commit) took 5.3 ms at the median and 7.6 ms at p95, and building that creator's file 33.2 and 49.0 ms; but that creator has 6 applications, while in the measured run it had about 155 deals added before the export was timed (30 whole deals and 125 for the bulk payments), each with its memo, proof, payment, record entries and notifications. So the 394 ms is the cost of exporting a very busy account, and it was there before item 82. The query count stays fixed with the number of deals (`tests/modules/me/test_export_query_count.py`), so this is rows, not a query per row. The export is limited to 3 an hour and is a document, not a screen, but the budget is the budget: it needs its own look (where the time goes at 150 deals, and whether the sections can be read leaner), proposed as a follow-up, not done here.

## Added 17 October: a brand's verified domain (item 74, D-106)

Measured with `scripts/measure_performance.py` (50 runs per read, 30 rounds of writes) on the same seeded data, on a laptop, as the database owner, three runs. Every campaign read now also loads its brands' verified domains, one query per response.

| Endpoint | p50 ms | p95 ms (three runs) | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /campaigns/discover` | 17.7–19.8 | 22.3, 39.7, 61.5 | 300 | OK |
| `GET /campaigns/{id}` | 13.5–16.5 | 17.0–21.6 | 300 | OK |
| `POST /brands/me/domain` | 20.6 | 28.0 | 500 | OK |
| `POST /brands/me/domain/check` | 19.4 | 31.5 | 500 | OK |
| `GET /brands/me/domain` | 12.9 | 19.1 | 300 | OK |

**Weak, said plainly:** discovery's median is 1 to 2 ms above 16 October's (15.6), the cost of the extra query, and its p95 varied between runs from 22 to 62 ms; its maximum, 408 to 476 ms, is each run's first, cold request, as before (298 ms on 16 October). The seeded brands have no verified domains, so the query reads an empty match; with many verified brands it is still one indexed lookup by brand id for the page. The check itself, two resolvers and a registry, runs in the background job and is not timed here: it is bounded by the client's timeouts (3 s to connect, 10 s to read, three attempts).

## Added 17 October: the admins' two-factor login (item 101, D-105)

Measured with `scripts/measure_performance.py` (30 logins) on the same seeded data as below (150 campaigns, 785 applications, 200 creators, 958 packages), on a laptop, as the database owner. Each login checks a phone code, decrypts the authenticator secret, checks its code under the factor's row lock, opens a session and tells every active admin.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /auth/admin/login` | 17.3 | 22.3 | 500 | OK |

**Weak, said plainly:** one admin in the database, so the alert is one notification per login; with the two founders it is two. Setting up an authenticator (`POST /auth/admin/second-factor`) is not timed: it runs once per admin, and does the same work minus the session.

## Added 16 October: takedowns (item 52, D-104)

Measured with `scripts/measure_performance.py` (50 runs per read, 30 deals) on freshly seeded data (150 campaigns, 785 applications, 200 creators, 958 packages), on a laptop, as the database owner. Inside the script's rolled-back writes, 30 campaigns are withheld on an order, the lists and discovery are read 30 times each with all 30 in place, and each is lifted.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /admin/takedowns` (preserves the text, tells the owner) | 20.0 | 26.8 | 500 | OK |
| `GET /admin/takedowns?active=true` | 10.2 | 12.9 | 300 | OK |
| `GET /me/takedowns` | 9.7 | 13.0 | 300 | OK |
| `GET /campaigns/discover`, 30 takedowns in place | 12.6 | 16.0 | 300 | OK |
| `POST /admin/takedowns/{id}/lift` | 17.8 | 20.6 | 500 | OK |

**Weak, said plainly:** 30 takedowns is a small table. The visibility check is a `NOT EXISTS` per candidate row inside the same query (no query per row), served by the partial unique index `uq_takedown_active_subject`, so it should stay flat as lifted takedowns pile up, but that is reasoned, not measured at volume. The same run's bulk mark-paid (25 rows) gave 547.1 ms p95 on 5 calls, the harness edge described on 14 October below; it is not on this item's path.

## Added 15 October: the report clocks (item 51)

Measured with `scripts/measure_performance.py --runs 50 --deals 30` on the same seeded data (600 campaigns, 3,986 applications, 900 creators, 4,641 packages), on a laptop. The admin reads run inside the script's rolled-back writes, after its 30 reports are filed, 30 calls each.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /reports` (now with its deadline and acknowledgement) | 15.8 | 18.4 | 500 | OK |
| `GET /reports/mine` | 12.9 | 17.1 | 300 | OK |
| `GET /admin/reports` (the queue, nearest deadline first) | 9.5 | 13.1 | 300 | OK |
| `GET /admin/reports/clocks` | 9.2 | 12.4 | 300 | OK |

**Weak, said plainly:** the queue held about 30 reports. The clocks are one aggregate over the whole report table, with no index on `resolved_at`, so they scan it: fine at pilot scale, and the first thing to index if the table reaches tens of thousands of rows. The warning job is not a request and is not timed here; it is one indexed query per batch of 50.

## Added 14 October: two new reads, and the bulk write at its edge

Measured with `scripts/measure_performance.py` on 600 campaigns, 3,986 applications, 900 creators and 4,641 packages, on a laptop.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /reports/mine` (item 102), 50 runs | 16.3 | 20.2 | 300 | OK |
| `GET /deal-memos/{id}/calendar.ics` (item 69), 30 deals | 13.4 | 19.7 | 300 | OK |

The calendar file is timed inside the script's write deals, because only those have agreed dates; the seeded data has no accepted deal.

**The bulk mark-paid (25 rows) is at the edge of its 500 ms budget in this harness, and today's figures do not settle which side.** Six runs gave a p95 of 615.8, 555.7, 543.5, 443.7 and 481.4 ms, and 320.2 ms in a run with 10 deals ahead of it; each p95 rests on only 5 calls. The cause documented on 30 September (below) fits: every request runs in a savepoint of one rolled-back transaction, and past 64 subtransactions PostgreSQL's visibility checks slow down; committed, as in production, the same calls ran flat at 341 ms p95. **Not yet re-measured committed since then**, and the database gained four indexes and the app its own login today, so it stays the write to watch: re-measure it committed, in a throwaway database, before launch or before the 25-row limit changes.

## Many people at once: the load test (12 October, item 5, D-092)

`scripts/load_test.py` (Locust) runs brands and creators through what they
really do, all at once: 16 endpoints, one write that changes nothing, each
simulated person signed in as a different seeded account so per-account rate
limits behave as they would for real people. It fails on any failed request
or any p95 over budget.

**Set-up:** one uvicorn process, as one production container runs it
(Dockerfile: one process per container). Seeded with 40 brands, 400
creators, 300 campaigns and 1,981 applications. A developer laptop under
Docker Desktop for Windows, the load generator on the same machine.

**200 people for 3 minutes: inside every budget.** 12,194 requests, none
failed, 68 a second.

| Endpoint | Requests | p95 |
|---|---|---|
| GET /campaigns/discover | 2,886 | 170 ms |
| GET /applications/me | 1,478 | 200 ms |
| GET /campaigns/discover/for-me | 1,421 | 220 ms |
| GET /deal-memos/mine | 1,171 | 170 ms |
| GET /me/attention | 984 | 210 ms |
| GET /creators/by-handle/{handle} | 978 | 130 ms |
| GET /creators/me/availability | 488 | 160 ms |
| PUT /creators/me/availability | 488 | 150 ms (budget 500) |
| GET /campaigns/{id}/summary | 433 | 220 ms |
| GET /campaigns | 420 | 180 ms |
| GET /creators (search) | 342 | 180 ms |
| GET /campaigns/{id}/applications | 327 | 220 ms |
| GET /notifications/unread-count | 232 | 150 ms |
| GET /payments/mine | 222 | 160 ms |
| GET /payments/mine/totals | 222 | 130 ms |
| GET /campaigns/{id}/report | 102 | 220 ms |

At 50 people every p95 was 43 to 170 ms (17 requests a second).

**400 people: one process falls over, and does not recover by itself.**
About 14% of requests failed with a 500 and some waited 90 seconds. The cause
is in the server log: `QueuePool limit of size 5 overflow 10 reached,
connection timed out, timeout 30.00`.

- A process has 15 database connections and up to 40 worker threads.
- A request takes its connection in the sign-in check, then waits for a
  thread to run the endpoint, while every thread waits for a connection.
- Nothing moves until a 30-second timeout fires and answers 500.
- After the load stopped, all 15 connections sat "idle in transaction" and
  even `/healthz` stopped answering. In production the container's health
  check would fail and ECS would restart it after about a minute and a half,
  dropping whatever was in flight.

**Fixed the same day (item 5a, D-093):** at most 12 requests in flight per
process, fewer than its 15 connections, so the freeze cannot form; a request
that finds no place within a second gets 503 "busy" with `Retry-After`.
Measured again, one process, same laptop:

| People | Requests in 3 min | Errors | Turned away busy | Aggregate p95 | After the load |
|---|---|---|---|---|---|
| 200 (before) | 12,194 | 0 | — | 190 ms | — |
| **200 (after)** | **12,394** | **0** | **0** | **62 ms** | — |
| 400 (before) | 812, then frozen | 14% (500s) | — | 61 s | stuck until restarted |
| **400 (after)** | **23,691** (133/s) | **0** | **2 (0.01%)** | **180 ms** | `/readyz` in 16 ms |
| **800 (after)** | **39,208** (218/s) | **0** | **48%, each within about 1 s** | **1 s** (the queue wait) | `/readyz` in 25 ms |

The 800-person run used 200 brands and 900 creators, so no account
exceeded its own rate limit.

Capping concurrency also made the normal case faster: at 200 people the
aggregate p95 fell from 190 to 62 ms, because the database is no longer
contended by more queries than it has connections.

**Honest capacity now:** one process serves about 130 requests a second
inside every budget (about 400 active people). Past that it turns the excess
away quickly and stays up. More people means more containers, and infra
does not add them by itself yet: it runs a fixed number (`api_desired_count`,
1 by default). Autoscaling on request count is a follow-up proposal
(infrastructure gate).

**Tracing costs little (D-094).** 200 people for 2 minutes, one process, on
the larger seed (200 brands, 900 creators, 600 campaigns, 3,986
applications), with a local Jaeger receiving the spans:

| Tracing | Requests | Median | Aggregate p95 | Failed |
|---|---|---|---|---|
| Off | 7,942 | 47 ms | 200 ms | 0 |
| 10% of requests (the default) | 7,941 | 46 ms | 230 ms | 0 |
| Every request | 8,004 | 51 ms | 220 ms | 3 turned away busy |

The spread is within run-to-run noise, and every endpoint stayed inside its
budget in each. The higher figures than at 200 people above come from the
larger seed, not from tracing.

**Two lessons from the first run, now in the script:**

- On Windows, `localhost` tries IPv6 first and waits about two seconds before
  falling back. Every new connection showed as a two-second request; use
  `127.0.0.1`.
- A creator's Passport is public only when published, so the test visits
  only published ones. Its 404s were correct answers.

## Added 30 September: creator search and reports

Built after the 26 September run, so measured separately: same seed (200
creators, 94 with a published Passport, 958 packages), 100 runs per read, 30
reports, one run on the same laptop.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /creators` (search, no filter) | 12.7 | 16.6 | 300 | OK |
| `GET /creators?niche&city` | 14.0 | 17.1 | 300 | OK |
| `GET /creators?platform&followers` | 15.4 | 19.8 | 300 | OK |
| `GET /creators?max_price&format` | 15.3 | 23.4 | 300 | OK |
| `GET /creators?q` (words) | 14.2 | 18.6 | 300 | OK |
| `POST /reports` | 12.7 | 15.2 | 500 | OK |

Search is the query a brand runs most, and every shape of it uses under a
tenth of the read budget. The same run re-measured every endpoint below; all
stayed inside budget and close to the 26 September figures.

**One number looked worse and was not.** The bulk mark-paid read 357 ms p50
and 459 ms p95 in that run, against 289 and 314 on 26 September. Twenty
rounds showed each call slower than the last: 292 ms rising to 477 ms. The
cause is the measurement, not the code. Every request in the script runs in
a savepoint of one transaction that is rolled back, and each bulk row adds a
savepoint of its own, so the rounds pile hundreds of subtransactions into one
transaction; past 64, PostgreSQL's visibility checks slow down. The same 20
rounds with every request committed, as in production, in a throwaway
database since deleted, stayed flat:

| Bulk mark-paid, 25 rows, 20 rounds | p50 ms | p95 ms | Range ms |
| --- | --- | --- | --- |
| Inside one rolled-back transaction | 379 | 477 | 291–477, rising |
| Each request committed | 283 | 341 | 269–341, flat |

The script keeps 5 rounds, and says why next to `BULK_ROUNDS`.

## Matching, both directions (30 September)

Measured after `scripts/refresh_embeddings.py` built real Qwen3 vectors for
the seed (94 published creators, 150 campaigns). 100 runs each; each case
uses the creator or campaign with the most candidates.

| Endpoint | Candidates | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- | --- |
| `GET /campaigns/discover/for-me`, creator with an embedding | 18 | 19.7 | 39.7 | 300 | OK |
| `GET /campaigns/discover/for-me`, creator without one | 19 | 19.4 | 27.7 | 300 | OK |
| `GET /campaigns/{id}/matches` (brand) | 20 | 31.5 | 50.6 | 300 | OK |

**Ranking by embeddings first cost 4 times more than not ranking:** 81 ms p50
and 101 ms p95 for the creator's list, on only 18 rows. The code fetched the
1,024-number vector into Python and sent it back as a query parameter, and
that round trip alone took about 50 ms. Reading the vector inside the query
takes about 1 ms. Both directions now do that, and ask first only whether a
vector exists. The brand side had the same pattern: 59.6 ms p95 on
25 September.

## Reads

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /campaigns/discover` | 9.1 | 11.8 | 300 | OK |
| `GET /campaigns/discover?city&niche` | 9.9 | 16.2 | 300 | OK |
| `GET /campaigns` (mine) | 12.5 | 19.9 | 300 | OK |
| `GET /campaigns/{id}` | 9.5 | 12.9 | 300 | OK |
| `GET /campaigns/{id}/applications` | 13.3 | 15.4 | 300 | OK |
| `GET /applications/me` | 15.0 | 25.0 | 300 | OK |
| `GET /auth/me` | 8.7 | 11.9 | 300 | OK |
| `GET /creators/{id}/media-kit` (10 packages) | 12.9 | 15.8 | 300 | OK |
| `GET /creators/by-handle/{handle}` (10 packages) | 9.9 | 12.9 | 300 | OK |
| `GET /rate-guidance` (niche and city) | 12.5 | 21.8 | 300 | OK |

## Writes

Every write a deal can go through, **including the deal record entry each one
seals** (D-057), plus the bank bulk transfer and the rate card. They run
inside one transaction that is rolled back, so the measurement leaves nothing
behind; that matters because a deal record entry cannot be deleted once
written.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `POST /campaigns` | 12.3 | 17.7 | 500 | OK |
| `POST /campaigns/{id}/publish` | 13.7 | 18.5 | 500 | OK |
| `POST /campaigns/{id}/applications` | 14.6 | 19.4 | 500 | OK |
| `POST /applications/{id}/shortlist` | 16.4 | 21.4 | 500 | OK |
| `POST /applications/{id}/accept` | 16.3 | 20.4 | 500 | OK |
| `POST /deal-memos/for-application/{id}` | 16.2 | 22.8 | 500 | OK |
| `POST /deal-memos/{id}/send` | 20.5 | 24.3 | 500 | OK |
| `POST /deal-memos/{id}/accept` | 20.4 | 25.4 | 500 | OK |
| `POST /deal-memos/{id}/proof` | 23.3 | 27.9 | 500 | OK |
| `POST /deal-memos/{id}/proof/{id}/approve` | 26.8 | 29.9 | 500 | OK |
| `POST /deal-memos/{id}/payment/mark-paid` | 23.3 | 25.6 | 500 | OK |
| `POST /deal-memos/{id}/payment/dispute` | 18.5 | 21.4 | 500 | OK |
| `POST .../payment/dispute/entries` | 17.6 | 23.2 | 500 | OK |
| `POST .../payment/dispute/close` | 18.5 | 25.1 | 500 | OK |
| `POST /deal-memos/{id}/payment/confirm` | 23.2 | 30.3 | 500 | OK |
| `POST /brands/me/payments/mark-paid` (25 rows) | 289.0 | 313.7 | 500 | OK, see below |
| `PUT /creators/me/channels/{platform}` | 11.9 | 16.5 | 500 | OK |
| `POST /creators/me/packages` | 13.1 | 18.0 | 500 | OK |
| `PATCH /creators/me/packages/{id}` | 13.1 | 16.7 | 500 | OK |
| `DELETE /creators/me/packages/{id}` | 10.8 | 14.3 | 500 | OK |
| `POST /creators/me/rate-card/publish` | 12.2 | 15.6 | 500 | OK |
| `POST /creators/me/rate-card/unpublish` | 11.6 | 14.4 | 500 | OK |

**The bulk mark-paid is the one to watch.** At its limit of 25 rows it uses
about two-thirds of the write budget: roughly 12 ms a row, because each row
takes its own lock, writes its own notification and seals its own deal record
entry, exactly as a single mark-paid does (D-043 chose that on purpose). It
is inside the budget with room, but it is the write most sensitive to a
slower database. **If the 25-row limit is ever raised, measure again first.**
Only 5 bulk calls were timed in this run, so its p95 is close to its maximum;
the other writes had 30 samples each.

The deal steps cost about 5 to 10 ms more than the campaign steps. That is
the record: a row lock on the deal, the parties' account ids, the previous
seal, and one insert. It buys a history nobody can quietly rewrite.

## PostgreSQL 18 did not make us faster, and that is fine

`docs/PLATFORM_AND_TECH_PLAN.md` gives PostgreSQL 18's asynchronous I/O as
worth "up to 2 to 3 times faster reads". **Our own measurement does not show
that**, and D-047's upgrade rule is explicit that a benchmark on someone
else's application does not count.

Measured the same day, same seed, same machine, 100 runs each:

| Endpoint | 16.15 p95 ms | 18.6 p95 ms |
| --- | --- | --- |
| `GET /campaigns/discover` | 12.7 | 12.4 |
| `GET /campaigns/discover?city&niche` | 11.1 | 10.9 |
| `GET /campaigns` (mine) | 11.7 | 15.8 |
| `GET /campaigns/{id}` | 10.5 | 9.6 |
| `GET /campaigns/{id}/applications` | 17.6 | 15.4 |
| `GET /applications/me` | 12.5 | 12.3 |
| `GET /auth/me` | 8.0 | 9.3 |

The two are indistinguishable. The differences are smaller than the
run-to-run variation: a first run against a freshly started 18 container read
several milliseconds slower across the board, and matched 16 once the cache
was warm.

**Why there is nothing to see.** Asynchronous I/O helps a workload that waits
on disk. At 150 campaigns and 786 applications the whole dataset sits in
memory, so there is no disk wait to remove. The gain, if it comes, comes at a
data size we do not have yet.

**This does not argue against 18.** The reasons in D-049 stand and none of
them was speed: native `uuidv7()`, statistics that survive an upgrade, exact
image tags, and pgvector pinned clear of CVE-2026-3172. The plan's row has
been corrected so nobody quotes a speed win we have not seen.

## The deal record's daily proof, and when it will need work

A proof (`GET /deal-memos/{id}/record/proof`) rebuilds that day's tree from
every deal on the platform, then walks it, so its cost grows with the number
of deals, not with the one asked about. The tree itself, measured on
27 September:

| Deals on the platform | Root | One proof's path |
| --- | --- | --- |
| 1,000 | 1.6 ms | 1.6 ms |
| 10,000 | 17.1 ms | 18.2 ms |
| 50,000 | 95.5 ms | 92.5 ms |

A proof does both, plus one query that reads a row per deal. At pilot scale
that is a few milliseconds. **Somewhere between 30,000 and 50,000 deals it
approaches the 300 ms read budget.** The fix is to store each checkpoint's
tree levels once, when the checkpoint is written, so a proof reads about 16
hashes instead of rebuilding the tree. That is a schema change, so it waits
for its own decision. **Trigger:** 20,000 deals, or a measured proof p95 above
150 ms, whichever comes first.

## Added 5 November: creator search in plain words (item 64, D-158)

`scripts/measure_performance.py --runs 50`, on 5 November 2026, on a scratch database seeded by `scripts/seed_dev_data.py` (150 campaigns, 785 applications, 200 creators, 958 packages), on the same laptop. The sentence read names a niche, a city, a follower range, a price, a format, a platform and a day.

| Endpoint | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /creators/search-reading` | 20.4 | 28.7 | 300 | OK |
| `GET /creators` (search, no filter), same run, for scale | 27.5 | 34.3 | 300 | OK |

One query per reading, whatever the number of creators (`tests/modules/matching/test_search_words_api.py::test_one_query_however_many_creators_and_places`). The query groups every findable creator's city, so it grows with creators, not with traffic; at 10,000 creators it has not been measured. The same run found the two writes this file already names over budget in this harness: the 25-row bulk mark-paid (p95 560.6 ms) and one data export built (671.2 ms). Neither was touched by this change.

## Added 6 November: matching ranked by meaning and exact words fused (D-167)

`scripts/measure_performance.py --runs 100`, on 6 November 2026, on the scratch database seeded by `scripts/seed_dev_data.py` (150 campaigns, 785 applications, 200 creators, 958 packages), the same laptop. Both matching routes join the script with this change. The old ranking was measured in the same session by running the same script against the previous `service.py`.

| Endpoint | Before p95 ms | After p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /campaigns/{id}/matches`, the busiest campaign | 46.3 | 33.8 | 300 | OK |
| `GET /campaigns/discover/for-me` | 30.7 | 25.4 | 300 | OK |

The word match is computed inside the structural filter, on every row that passes it, with no index: no measurable cost on the seeded data (the difference is within run-to-run variation, so it is not claimed as a gain). Queries per list: two on the brand's side (whether the campaign has a vector, then the list), three on the creator's (the same two, then the brands' payment records), whatever the list's length.

**After the independent review, the same evening.** Words are now counted once each (distinct shared words over the square root of the document's distinct words) instead of `ts_rank` over an any-word query. Measured back to back on the same laptop, same seeded data, `--runs 100`, before and after the change: matches 38.5 then 37.2 ms p95, campaigns-for-me 30.5 then 37.6, within run-to-run variation; both far inside 300.

**The seeded data understates the worst case, so it was measured on its own** (a SELECT-only script over `generate_series` rows, 30 runs each, the word match alone, texts at their maximum lengths: a 500-character bio, a 120-character title with a 4,000-character description):

| Pool after the filter | Creator's side (briefs 4,120 chars), p95 ms | Brand's side (bios 500 chars), p95 ms |
| --- | --- | --- |
| 50 | 34.0 (`ts_rank` 22.3) | 6.8 (9.5) |
| 200 | 118.2 (90.4) | 14.2 (38.7) |
| 1,000 | 532.5 (448.6) | 90.6 (154.9) |

The cost was reading each row's text into words on every request; a GIN index would not help, since nothing filters by words. The creator's side passed the 300 ms read budget somewhere between 200 and 1,000 open campaigns of maximum length in one city and niche.

**Fixed the same evening (D-173): the words stored with each row**, as generated columns the database keeps (`creator.bio_words`, `campaign.brief_words`), read rather than recomputed. Measured the same way, the stored words in a temporary table, 30 runs each:

| Pool after the filter | Creator's side, p95 ms (computed per request) | Brand's side, p95 ms (computed per request) |
| --- | --- | --- |
| 50 | 6.0 (34.0) | 1.6 (6.8) |
| 200 | 34.6 (118.2) | 12.1 (14.2) |
| 1,000 | 88.7 (532.5) | 15.1 (90.6) |

What remains per row is unnesting the stored words and comparing each with the query's: linear in the pool, inside the budget at 1,000 maximum-length campaigns.

## Every route, 6 November 2026, on `main`

`scripts/measure_performance.py --runs 50` on `main` at `916189d` (matching's stored words, D-173, included), the seeded scratch database (10 brands, 200 creators, 150 campaigns, 785 applications, 958 packages), the same laptop, PostgreSQL 18 with pgvector 0.8.7. One run; the docs test ran against the same database for a few seconds during it.

**73 timings: 71 within budget, 2 over.**

| Over budget | p95 ms | Budget | Why, and what acts on it |
|---|---|---|---|
| `POST /brands/me/payments/mark-paid` (25 rows) | 743.8 | 500 | Known since 30 September: each request runs in a savepoint of one rolled-back transaction, and past 64 subtransactions PostgreSQL's visibility checks slow; committed, the same calls ran at 341 ms (section "Added 18 October: the bulk mark-paid, committed"). Still the write to re-measure committed before the 25-row limit changes |
| Job: one data export built | 686.4 | 500 | A background job since D-111: nobody waits on it, and the person is told when it is ready. The budget is the write budget applied to a job, so it is shown, not hidden |

**The slowest reads within budget, p95:** `GET /campaigns/discover` 117.5 ms (its first run, a cold start, peaked at 643.9), `GET /campaigns/{id}/matches` for the busiest campaign 60.9, `GET /campaigns` (mine) 55.8, `GET /creators/by-handle/{handle}` 51.7. **The slowest writes within budget:** a draft with two images 127.7, approving a draft 91.0. Every other route under 65 ms.

**What this run settles:** the search, discovery and matching figures now include the block filter (item 59) and the takedown filter (item 52), which earlier figures predated (section "What is not measured yet", corrected below).

## Added 12 November: applications closing at midnight in Tamil Nadu (audit C11, D-180)

`scripts/measure_performance.py --runs 100`, on 12 November 2026, on branch `fix/c11-applications`, the seeded local database (151 campaigns, 788 applications, 203 creators, 958 packages), the same laptop. Four routes the change touches join the script with it: city figures, the attention list (a creator's and a brand's), and, as phase 1c of the writes, an invitation sent and accepted and a counter-offer made and accepted, each taking the campaign's shared lock (`applying.lock_for_joining`) before its checks. The run shared the database server with another worktree's test suite, on a database of its own.

| Endpoint the change touches | p50 ms | p95 ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /campaigns/discover` | 35.2 | 49.3 | 300 | OK |
| `GET /campaigns/discover?city&niche` | 22.3 | 31.3 | 300 | OK |
| `GET /campaigns/discover/for-me` | 25.8 | 42.1 | 300 | OK |
| `GET /campaigns/{id}` | 21.4 | 35.9 | 300 | OK |
| `GET /cities/{city}/figures` | 17.9 | 31.2 | 300 | OK |
| `GET /me/attention` (creator) | 33.0 | 54.1 | 300 | OK |
| `GET /me/attention` (brand) | 41.3 | 71.3 | 300 | OK |
| `POST /campaigns` | 25.6 | 63.7 | 500 | OK |
| `PATCH /campaigns/{id}` | 34.4 | 51.2 | 500 | OK |
| `POST /campaigns/{id}/publish` | 35.1 | 44.8 | 500 | OK |
| `POST /campaigns/{id}/applications` | 31.0 | 45.2 | 500 | OK |
| `POST /campaigns/{id}/invitations` | 42.5 | 65.5 | 500 | OK |
| `POST /applications/{id}/accept-invitation` | 36.1 | 42.8 | 500 | OK |
| `POST /applications/{id}/offers` | 39.7 | 60.6 | 500 | OK |
| `POST /applications/{id}/offers/{id}/accept` | 39.9 | 54.5 | 500 | OK |

The shared lock adds no measurable cost: applying was 112.5 ms p95 on the first run of the day and 45.2 on this one, the difference being run-to-run variation, not the change. Two timings over budget, neither touched by this change: the 25-row bulk mark-paid at 861.7 ms (971.3 on the first run), whose rebuild as one ordered lock is audit C16 (pull request #114, not yet merged), and one data export built at 605.3 ms (461.0 on the first run), a job nobody waits on.

**Re-measured after the independent review's fixes** (the campaign locked before the application on accepting an invitation and on offers; the year-ahead bound; counter-offers on an invitation closed with its day), same script, same data, 12 November 2026, at commit `4994034` with `main` merged in. Two other sessions' test suites were running on the same database server throughout, so every figure is higher than the quiet run above; it is a pessimistic reading, and every route the change touches is still inside its budget. p95 in ms: discovery 80.3, with city and niche 44.6, for-me 45.2, a campaign 42.0, a brand's own list 61.4, city figures 37.1, the attention list 72.0 (creator) and 89.5 (brand); creating 131.4, changing 116.8, publishing 96.4, applying 106.6, an invitation 132.0 and accepting it 93.9, an offer 120.1 and accepting it 124.8. Over budget, untouched by this change: the 25-row bulk mark-paid at 957.6 ms (audit C16) and one data export built at 993.9 ms, a job nobody waits on.

## What is not measured yet

- **Availability (D-083) and repeat deals (D-084)**: not in the script. Query-count tests prove neither adds a query per row; only a timed run proves they stay inside the budget. Invitations are measured since 12 November (above). (UPI pay details and blocking, listed here until 6 November, are now measured: the UPI routes directly, the block check inside every search, discovery and matching figure of 6 November.)
- **Writes beyond the deal, disputes, bulk mark-paid, the rate card and
  reports.** Profile and campaign edits are single-row writes of the same
  kind, but they are not in the script yet.
- **Most of the admin side** (D-061). The report queue, its clocks and
  takedowns are measured (6 November); account lookup and the admin log are
  not. Admins are few and their screens are not on a user's path.
- **Under load, on real hardware.** The load test exists (above) and was run
  on a laptop with the load generator on the same machine. A staging run
  against the real database, from another machine, is owed once AWS is up.
- **At real scale.** 150 campaigns is a pilot-sized seed, not a year of
  trading. The figures say the queries are not accidentally quadratic; they
  do not say what happens at a hundred times the rows.
- **Anywhere but a laptop.** Hosting is chosen (AWS Mumbai, D-062) but not
  yet deployed, so there is no staging number. A managed database across a
  network will not look like this.

## Running it yourself

The load test:

```powershell
uv run python scripts\seed_dev_data.py --reset --brands 40 --creators 400 --campaigns 300 --applications 2000
uv run uvicorn app.main:app --no-server-header
uv run --group load locust -f scripts/load_test.py --headless --host http://127.0.0.1:8000 --users 200 --spawn-rate 25 --run-time 3m
```

One endpoint at a time:

```powershell
docker compose up -d
uv run alembic upgrade head
uv run python scripts\seed_dev_data.py
uv run python scripts\measure_performance.py --runs 100 --deals 30
```

Add `--explain` to see the query plans behind each endpoint and confirm the
indexes are used.

## Creator search at 10,000 creators

`GET /api/v1/creators`, measured on 27 September with **10,000 extra published
creators and 34,920 packages** inserted inside a transaction and rolled back
afterwards, 30 runs per search:

| Search | p50 ms | p95 ms | Budget |
| --- | --- | --- | --- |
| No filters | 17.7 | 19.5 | 300 |
| Niche and city | 16.0 | 22.7 | 300 |
| Instagram, 10k to 50k followers | 18.7 | 29.8 | 300 |
| Reels under ₹10,000 | 32.2 | 37.6 | 300 |
| All of those together | 32.6 | 37.0 | 300 |
| Words in handle, name or bio | 39.0 | 60.6 | 300 |

No index was added: the slowest, a word search with no text index, uses a
fifth of the budget at fifty times the pilot's size. **Trigger for a trigram
index on the searched text:** a measured word-search p95 above 150 ms, or
100,000 published creators. It would be a migration, so it needs its own
approval.

## Added 2 January 2027: names written without their spaces (D-273)

Only the check itself was timed, not a route: 20 names, a page of campaigns, against the 17 curated ones, 60 pages, three runs each, on the development machine. First sight of a name: 4.0 to 4.1 ms at p50 and 6.3 to 8.4 at p95 before, 4.6 to 6.1 and 7.3 to 9.4 after. Names seen before: 2.5 to 3.1 ms at p50 and 4.2 to 14.1 at p95 before, 4.2 to 4.6 and 6.5 to 12.2 after. No query is added.

## Added 24 December: look-alike names with 500 verified brands (D-248)

Timed in-process on the seeded database plus 500 made-up verified brands, inside one rolled-back transaction, 50 runs a route, on a laptop with other test runs going, on 25 December, on the final code; the script was scratch, not kept. Budget 300 ms for reads, 500 for writes. "First" is the first request with every remembered name forgotten; only the first row's is also the process's first.

| Route | First, ms | p50 ms | p95 ms |
| --- | --- | --- | --- |
| `GET /campaigns/discover` | 928 | 52.2 | 111.6 |
| `GET /campaigns/{id}` | 171 | 43.0 | 77.2 |
| `GET /brands/{id}/reliability` | 541 | 35.3 | 41.4 |
| `GET /brands/me` | 154 | 37.6 | 45.7 |
| `GET /admin/brands/look-alikes` | 311 | 198.9 | 296.5 |
| `POST /campaigns/{id}/publish` | 247 | 70.7 | 106.8 |
| `PATCH /brands/me` (a rename) | 186 | 42.5 | 53.3 |

The admin list is only just inside its budget at this size. Sending a direct offer runs the same check as publishing and was not timed.

The same campaign page on the code before took 1,266.8 ms at p50 and 2,113.9 at p95 (16 runs). The admin list was 861.4 before names were looked up by likeness and slips checked directly. The first request after a start works every name out once and can be over the budget; the pilot has 10 brands. Above about 500 verified brands `docs/ARCHITECTURE_SCALE.md` S10 is due.

## Added 25 December: what the creator says about a payment (D-249)

One brand with 40 finished deals built through the API (20 payments confirmed, 5 of them 20 days after the creator had said they never came; 8 the creator says never arrived, 8 unanswered, 4 not marked sent; a third past their due date), on the seeded data (150 campaigns), in process, 60 requests each after the first, nothing else running, laptop, 26 December 2026, on the finished code. Rolled back afterwards.

| Route | p50 ms | p95 ms | Budget |
|---|---|---|---|
| `GET /brands/{id}/reliability` | 32.8 | 46.0 | 300 |
| `GET /deal-memos/{id}` | 35.5 | 45.0 | 300 |
| `GET /deal-memos/{id}/payment` | 27.1 | 35.7 | 300 |
| `GET /deal-memos/mine` (50 a page) | 50.9 | 64.1 | 300 |
| `GET /payments/mine` (50 a page) | 32.3 | 46.2 | 300 |
| `GET /me/attention`, brand | 59.9 | 80.3 | 300 |
| `GET /me/attention`, creator | 58.0 | 77.3 | 300 |
| `GET /campaigns/discover` | 32.4 | 48.9 | 300 |
| `GET /campaigns/{id}/report` | 50.9 | 71.4 | 300 |
| `GET /admin/numbers`, before Postgres refreshed its statistics | 275.1 | 317.1 | 300 |
| `GET /admin/numbers`, after | 172.1 | 210.0 | 300 |
| `POST /deal-memos/{id}/payment/not-received` | 60.4 | 84.7 | 500 |
| `DELETE /deal-memos/{id}/payment/not-received` | 50.9 | 61.6 | 500 |

The founders' numbers go over the budget only while the bulk data is newer than Postgres's statistics (autovacuum refreshes them), and D-249 is not why: on the same data, its new condition switched on and off by turns, the p50 was 205.1 ms with it and 199.6 without (p95 310.4 and 325.6), and 172.1 and 171.3 after `ANALYZE` (p95 210.0 and 217.5), 40 requests each.

Not measured: a brand with hundreds of deals. Its record is worked out from every payment it has, so its time grows with them.

## Debts that follow whoever hands a brand over (D-250, 27 December 2026)

A brand's record now also reads the unconfirmed deals its owner agreed for a brand they handed over: one more query for each read, however many brands. Timed in-process through the test client, 80 requests each, on a laptop with other work running; the script was scratch, not kept.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `GET /brands/{id}/reliability`, 30 payments of its own | 28.3 | 36.9 | 300 |
| `GET /brands/{id}/reliability`, 30 carried | 30.3 | 37.0 | 300 |
| `GET /brands/me/team/ownership`, 30 unfinished deals | 33.3 | 46.6 | 300 |

The last works out the stage of every deal the brand has, so its time grows with them. Not measured: a brand with hundreds of deals, and the hand-over itself, which gains one read and one insert.

## Proof that is sent again and again (D-252, 30 December 2026)

When silence approves a proof, and whether a brand may ask for another fix, are worked out from every proof on the deal. So one deal was taken to 80 proofs, each sent back, far past any real one. Timed in-process through the test client on a laptop; the script was scratch, not kept. The writes were timed as the history grew from none to 80.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `GET /deal-memos/{id}/proof`, 80 proofs | 36.8 | 58.2 | 300 |
| `GET /deal-memos/{id}/calendar.ics` | 31.4 | 48.9 | 300 |
| `GET /me/attention`, brand | 55.4 | 75.7 | 300 |
| `POST /deal-memos/{id}/proof` | 82.5 | 111.7 | 500 |
| `POST /deal-memos/{id}/proof/{id}/request-revision` | 95.4 | 127.1 | 500 |
| `POST /deal-memos/{id}/cancel`, refused | 48.0 | 65.4 | 500 |

A brand's cancellation that goes through reads every proof once more, to say whether any work could be opened (D-255). Measured the same way, 50 cancellations each:

| `POST /deal-memos/{id}/cancel`, done | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| Nothing sent yet | 63.8 | 89.1 | 500 |
| 1 proof | 69.1 | 92.1 | 500 |
| 80 proofs | 77.8 | 141.1 | 500 |

Not measured: a brand with hundreds of proofs waiting at once, and the job that sends a broken proof back, which no person waits on.

## Alerts in a browser (D-254, 30 December 2026)

On a database of 5,000 people with alerts on and 100,000 notices. Timed in-process through the test client on a laptop with other work running, 60 requests each, by a person with 10 browsers; the script was scratch, not kept. The p95 is the slower of two runs, except turning off, timed once.

| Request | p95 ms | Budget ms |
|---|---|---|
| `GET /me/alert-browsers`, 10 browsers | 20.2 | 300 |
| `GET /me/alerts/reach` | 23.0 | 300 |
| `PUT /me/alert-browsers` | 44.4 | 500 |
| `POST /me/alerts/test`, to 10 browsers | 26.5 | 500 |
| `DELETE /me/alert-browsers/{id}` | 19.8 | 500 |

The job, which nobody waits on: 24 ms to find nothing new, 792 ms to plan 1,000 alerts, and 19.7 s to encrypt, sign, send and record 1,000 of them to a stand-in that answers at once.

Not measured: a real push service's own time, which is added to each alert, and the job with many alerts waiting for a service that is slow or down.

## A payment that came to less than agreed (D-257, 31 December 2026)

One brand with 41 paid deals, each with its payment confirmed, undone, said to be less and answered. Timed in-process through the test client on a laptop with other work running, 40 requests each (80 of the first); the script was scratch, not kept.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `POST /deal-memos/{id}/payment/received-less`, said again after an undo (timed later, with test runs beside it) | 66.4 | 103.7 | 500 |
| `DELETE /deal-memos/{id}/payment/received-less` | 47.0 | 62.3 | 500 |
| `POST /deal-memos/{id}/payment/received-less/answer` | 86.4 | 95.9 | 500 |
| `POST /deal-memos/{id}/payment/confirm` | 68.8 | 84.1 | 500 |
| `DELETE /deal-memos/{id}/payment/confirm`, a complaint and its answer standing again (timed later, with test runs beside it) | 86.8 | 140.8 | 500 |
| `GET /brands/{id}/reliability` | 51.9 | 73.5 | 300 |
| `GET /payments/mine`, 50 a page | 36.8 | 51.1 | 300 |
| `GET /payments/mine/totals` | 29.2 | 37.6 | 300 |
| `GET /me/attention`, brand | 57.3 | 69.0 | 300 |
| `GET /deal-memos/{id}/payment` | 30.3 | 45.9 | 300 |
| `GET /campaigns/{id}/report`, one deal | 69.9 | 86.1 | 300 |
| `GET /admin/numbers`, 34 payments confirmed in the week | 111.0 | 128.4 | 300 |
| the same with the rule on what each payment is marked with taken out | 95.7 | 112.6 | 300 |

The founders' numbers took 284.5 ms at p50 and 321.2 at p95, over the budget, until each payment's mark was worked out once instead of inside each count, and its SQL built once instead of on every request. Part of that was this laptop: a query of 12,000 characters or more waits about 50 ms on the way to Postgres in Docker, whatever it asks (`select 1` padded to that length, 15 runs each), and one of 8,000 does not.

Not measured: a brand with thousands of deals, and a report on a campaign with many.

## A sign-in that may be a stranger's (AU1, 30 December 2026)

With 20,000 other accounts, 100,000 sessions and 10,000 returns open. Timed in-process through the test client on a laptop with other work running, 40 requests each, every one a new account; the script was scratch, not kept. The figures are the slower of two runs. A run before them, on a busier machine, put the passkey list's p95 at 388.6 ms, over its budget, with the same p50.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `POST /auth/otp/verify`, opening a return | 52.5 | 119.3 | 500 |
| `GET /auth/me`, limited | 23.1 | 113.2 | 300 |
| `POST /auth/refresh`, limited | 38.2 | 101.7 | 500 |
| `GET /me/passkeys` | 24.4 | 198.3 | 300 |
| `GET /me/sessions` | 29.9 | 126.1 | 300 |
| `POST /me/returns/lock` | 38.4 | 213.5 | 500 |
| `DELETE /me/returns/lock` | 31.9 | 119.9 | 500 |
| `POST /me/returns/vouch/{session_id}` | 47.7 | 95.9 | 500 |

Recovery codes, measured the same way on 31 December 2026, 50 new accounts, otherwise empty database:

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `GET /me/recovery-codes` | 35.8 | 86.9 | 300 |
| `POST /me/recovery-codes` | 74.0 | 236.3 | 500 |
| `POST /me/returns/confirm/code` | 83.0 | 208.6 | 500 |

A number that holds two accounts, the other away for 40 days with 20 sign-ins behind it, 59 runs beside the same 20,000 accounts and 100,000 sessions, 31 December 2026, other work running:

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `GET /me/phone-change` | 40.8 | 61.8 | 300 |

Not measured: confirming by the website's domain, whose time is the DNS answer's, and the job that tells a team.

## One UPI reference on two payments (D-260, 31 December 2026)

A brand with 5,000 payments among 105,000, timed in-process through the test client on a laptop with other work running, 40 requests each (20 of the bulk); the script was scratch, not kept. "Before" is `main` at `6f5a025c` on the same data, a minute earlier.

| Request | Before p95 ms | p50 ms | p95 ms | Budget ms |
|---|---|---|---|---|
| `GET /deal-memos/{id}/payment` | 37.2 | 45.2 | 59.9 | 300 |
| `GET /payments/mine`, 50 a page | 112.5 | 166.6 | 196.3 | 300 |
| `POST /deal-memos/{id}/payment/mark-paid` | 103.2 | 113.1 | 138.5 | 500 |
| `POST /brands/me/payments/mark-paid`, 25 rows | 298.3 | 406.1 | 434.9 | 500 |

The search by itself took 734 ms for one payment without its two indexes, reading all 105,000 rows, and 0.9 ms with them.

The figures after were taken with one small read more on each payment than this change makes.

Not measured: a creator with payments from many large brands.

## Correcting a payment reference (D-261, 31 December 2026)

The same brand, data, laptop and scratch script as D-260 above, 40 requests.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `POST /deal-memos/{id}/payment/correct-reference` | 105.8 | 131.4 | 500 |

The figures after for D-260 hold the one read more this adds to each payment and each page of them.

## Raising, answering and ending a dispute (D-263, 31 December 2026)

The same data and laptop as D-260 above, 40 deals of different creators; 39 requests each for the first three rows, 19 for the rest. Other work was running on the laptop.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `POST /deal-memos/{id}/payment/dispute` | 84.6 | 106.9 | 500 |
| `GET .../payment/dispute` | 38.3 | 44.7 | 300 |
| `POST .../dispute/entries` | 65.8 | 82.5 | 500 |
| `POST .../dispute/close` | 86.7 | 99.9 | 500 |
| `POST .../payment/confirm`, ending a dispute | 130.1 | 149.3 | 500 |
| `DELETE .../payment/confirm`, opening it again | 128.8 | 169.7 | 500 |

## Sending and reading proof, with the check for a reuse (D-267, 1 January 2027)

A creator with 601 deals and over 500 proofs, far more than a real one, in a database of 105,041 deals. 39 requests each after the first, on the development laptop with other work running.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `POST /deal-memos/{id}/proof` | 214.4 | 237.8 | 500 |
| `GET /deal-memos/{id}/proof` | 92.9 | 115.5 | 300 |

The check takes about 57 ms at that size, and a proof sent runs it twice.

## What holds an account's deletion (D-270, 1 January 2027)

One brand and one creator with 40 unfinished deals between them, 100 reads each after 5 to warm up, through the test client against local Postgres 18, with other tests running on the same machine. Milliseconds.

| Route | p50 | p95 | Budget |
|---|---|---|---|
| `GET /me/deletion` (brand) | 26.4 | 60.6 | 300 |
| `GET /me/deletion` (creator) | 24.7 | 49.2 | 300 |
| `GET /me/attention` (brand) | 50.1 | 73.8 | 300 |
| `GET /me/attention` (creator) | 44.3 | 62.6 | 300 |

The number of queries does not grow with the deals (`test_deletion_holds_api.py`).

## A payment sent again, and both came (D-271, 2 January 2027)

A brand with 5,062 payments among 105,000, 30,042 of them answered, in-process on the development laptop; 20 requests each after the first, 41 of the first row. The script was scratch, not kept.

| Request | p50 ms | p95 ms | Budget ms |
|---|---|---|---|
| `POST /deal-memos/{id}/payment/not-received` | 107.1 | 140.6 | 500 |
| `GET .../payment/pay-details`, paying again | 59.6 | 85.5 | 300 |
| `POST .../payment/sent-again` | 134.0 | 189.7 | 500 |
| `POST .../payment/bank-says-arrived` | 112.4 | 136.7 | 500 |
| `POST .../payment/received-twice` | 84.1 | 137.5 | 500 |
| `DELETE .../payment/received-twice` | 61.2 | 105.3 | 500 |
| `GET .../payment` | 64.7 | 79.1 | 300 |
| `GET /payments/mine`, 50 a page | 133.7 | 154.4 | 300 |
| `GET /me/attention` (creator, one deal) | 60.8 | 96.1 | 300 |

## A brand's cancellations beside how it pays (D-272, 2 January 2027)

`GET /brands/{id}/reliability`, in-process on the development laptop, 20 requests after the first, two runs each way, on a copy with 105,000 payments. Budget 300 ms. The script was scratch, not kept. The count adds seven queries however many deals.

| Brand | Count | p50 ms | p95 ms |
|---|---|---|---|
| 250 deals, 25 cancelled | off | 160.1, 166.7 | 207.4, 357.2 |
| 250 deals, 25 cancelled | on | 185.9, 180.0 | 233.5, 232.9 |
| 5,084 deals, 300 cancelled | off | 1,284.7, 1,278.3 | 1,502.3, 1,618.2 |
| 5,084 deals, 300 cancelled | on | 1,461.0 | 1,667.0 |

A brand of thousands of deals is over the budget with the count off as well. At 250 deals most of the time is not the database's work (its own timings were 0.1 and 1.8 ms) but sending hundreds of ids one by one; giving them as one list is the first thing to try, before any brand nears a thousand deals.

In the tests' own small database, in-process: cancelling took 83.6 ms at p50 and 125.0 at p95 with the count off (40 requests), 85.5 and 147.3 with it on (20), against 500. The records of 20 brands, as a page of matches reads them, took 9.7 and 16.6 ms off, 37.0 and 55.3 on (40 each): the records alone, not that route.

## City figures and fair-rate guidance leaving out what is hidden (D-275, 2 January 2027)

200 reads each through the test client, 5 not counted first, on a copy of the seeded local database (204 creators, 958 packages) with 20 creators withheld, on the development laptop. The code before and after, one run each, minutes apart.

| Endpoint | p95 before, ms | p95 after, ms | Budget | Verdict |
| --- | --- | --- | --- | --- |
| `GET /cities` | 30.8 | 31.2 | 300 | OK |
| `GET /cities/{city}/figures` | 44.1 | 42.4 | 300 | OK |
| `GET /rate-guidance` (niche and city) | 39.0 | 33.8 | 300 | OK |
