# Proposal: a trends corner and tips by niche (D-pending)

**Status: proposed, not approved.** Written 5 December 2026 in Erode Harish's session, at his request ("I want my app to show the ongoing trends and a suggestion corner from the ongoing trends and give some tips according to their niche"); he chose the sources below. It adds to the product plan, which `CLAUDE.md` section 0b rule 2 makes both founders', and its backend is Adhi's; so it is "D-pending" until Adhi's yes is recorded on `main`. It keeps its place in the order of work: proposed now, tested in B2's interviews (whether creators and brands value it, D-213), built in step C-iii. **Not reviewed by a second person.**

## The decision

```
DECISION NEEDED: a trends corner and niche tips, from our own data and from outside trends
Context:      Creators want to know what to make next; brands want to know what is working. No
              outside source gives Instagram's trends directly: Instagram's API has no trending
              reels or audio, and its hashtag search is capped at 30 hashtags per account in a
              rolling 7 days and needs Meta's review; Google's Trends API is an alpha open to
              approved applicants. What only Colyv has is what Tamil Nadu brands actually ask for.
Option A:     Our data first, outside trends as access allows. (1) From Colyv's own data, as
              aggregates with thresholds: the niches and cities getting campaigns this month,
              the formats and budgets brands ask for, rising fair rates, and the festival calendar
              with when brands start posting for each. (2) Outside trends, applied for now: Google's
              Trends API (search interest by Tamil Nadu region, on approval of the alpha) and Meta's
              hashtag access (within its limits, after app review). (3) Tips per niche, written by
              a model only from the facts in (1) and (2), each tip showing the facts it rests on,
              labelled as a suggestion, refreshed daily.
              | + trends nobody else in Tamil Nadu has (brands' real demand) | + honest: every tip
              shows its facts | − outside sources wait on approvals | − a model can phrase a fact
              wrongly | effort L
Option B:     Our data only, no outside trends and no model: the facts shown plainly.
              | + simplest, nothing to approve | − no Instagram or search trends; no tips | effort M
Option C:     Founder-written tips each week per niche.
              | + full control | − does not scale; depends on time | effort S, ongoing
Recommended:  A (Erode Harish's choice), with (1) first, since it waits on nothing.
Risk & rollback: a tip that is wrong or reads as a promise ("this will go viral"): prevented by
              tips built only from listed facts, never promising results, checked against the
              banned-claim list before showing, and a "this tip is wrong" report; switched off per
              source in GET /api/v1/features without losing anything else.
→ Approve A, B, C, or modify?
```

## What it needs

- **Aggregates (backend, `insights` module, Adhi's area):** counts and medians per niche and city per month, with a floor (nothing shown below a minimum number of campaigns or creators, as D-056 and D-200 do), never one brand's or creator's data, never personal data.
- **Outside sources:** applications by a founder for Google's Trends API alpha ([Google, "Get early access"](https://developers.google.com/search/apis/trends)) and Meta's hashtag access (needs the company and app review); each switched on only when granted, each labelled with its source and date.
- **Tips:** generated in a daily background job (DBOS, `CLAUDE.md` section 3), never during a request; the model's input is the aggregates and outside figures only, never personal data (constraint 2's spirit); each tip stored with the facts it rests on. The model and its cost are a dependency decision.
- **Screens (step C-iii):** a corner on Today for creators (by their niches) and for brands (by their campaigns' niches), each trend with its source and date.

## Rules it keeps

- **Facts, never verdicts** (`docs/standards/ux.md` section 1): every figure with its source, date and sample size; "not enough data yet" when that is the truth.
- **No dark patterns** (`legal.md` section 3.5): no fake urgency; a festival date is real or not shown.
- **No promised results:** tips never claim reach, virality or earnings.
- **Constraint 6:** what a tip may say about advertising (ASCI) is checked against the validation pack, never guessed.

## The twelve dimensions

| Dimension | Here |
|---|---|
| Quality | Aggregates tested for their floors and for never exposing one account; tips tested to cite only supplied facts (a tip naming a fact not in its input fails); the banned-claim list tested |
| Novelty | Generic trend tools show global or national trends; ours shows what Tamil Nadu brands are paying for this month, by niche and city, with tips that cite their facts. Competitors' trend features not yet researched (B6) |
| Architecture | The `insights` module (layer 3), beside city figures and fair-rate guidance; a daily job; two optional outside sources behind switches. `docs/ARCHITECTURE_SCALE.md` unchanged |
| Research | Instagram API limits: [Elfsight](https://elfsight.com/blog/instagram-graph-api-complete-developer-guide-for-2026/), [Zernio](https://zernio.com/blog/instagram-graph-api); Google Trends API alpha: [Google Search Central, 24 July 2025](https://developers.google.com/search/blog/2025/07/trends-api), [Google, early access](https://developers.google.com/search/apis/trends); all read 5 December 2026. Meta's own pages to be checked in B6 |
| Security | Read-only figures; the outside API keys are secrets in the secret store, never in code. STRIDE: spoofing and tampering of outside data (fetched over TLS from the official endpoints only); repudiation (each tip stores its facts and model version); information disclosure (floors, aggregates only); denial of service (daily job, cached; a source down shows yesterday's figures with their date); elevation of privilege (none: nobody writes trends) |
| Privacy and law | No personal data in aggregates or model input; floors as D-200. `legal.md` sections on claims and ranking touched |
| Trust and safety | A brand gaming trends by posting fake campaigns: campaigns count only once posted by verified brands and after the floor; tips never name a brand or creator |
| Performance | The corner reads one cached daily result: one query, within the read budget |
| Design | One corner on Today per role, each item with its source and date. One call |
| Business | A reason to open Colyv every day, for creators and brands; tested in B2 before it is built. Cost: the model's daily run and any outside API fees, measured before the build |
| Reliability | A source down or a job failed: the corner shows the last good figures with their date, never empty and never stale without saying so; the job retries and alerts |
| Maintainability | Each source behind its own switch and adapter, so one can be added or removed without touching the others or the apps' contract |
