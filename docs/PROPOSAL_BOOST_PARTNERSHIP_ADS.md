# Proposal: a brand boosts a creator's reel as a Meta partnership ad (D-pending)

**Status: proposed, not approved.** Written 5 December 2026 in Erode Harish's session, at his request ("I want the brand to boost the reel using Meta ads ... I need this feature"); he chose the version below. It changes the product plan, which `CLAUDE.md` section 0b rule 2 makes both founders', and it adds a memo term, which is Adhi's backend; so it is "D-pending" until Adhi's yes is recorded on `main`. It is option C of D-213 made concrete, and keeps its place in the order of work: proposed now, designed in B6, built in step C-iii. **Not reviewed by a second person.** Every fact about Meta below is from secondary sources read on 5 December 2026 and must be checked against Meta's own developer pages in B6 (D-213 consequence 3).

## The decision

```
DECISION NEEDED: a brand boosts a creator's reel as a Meta partnership ad, code first, API later
Context:      Brands want reach beyond the creator's own followers; Meta's partnership ads run
              a creator's post as an ad from the brand's ad account, with the creator's handle on
              it, once the creator gives permission (a partnership ad code, or an account-level
              permission, some now expiring). Doing it inside Colyv through Meta's Marketing API
              needs Meta's app review and business verification, which need the company (blocked,
              docs/BACKEND_COMPLETE.md section 4).
Option A:     Code first, API later. Step 1 (no Meta approval needed): the memo states whether the
              work may be boosted and for how many days; on a deal that allows it, the creator taps
              "Allow boosting", makes Instagram's partnership ad code and pastes it into Colyv; the
              brand sees the code and plain steps to boost the reel in Meta Ads Manager; the sealed
              deal record notes the permission and its dates. Step 2 (after the company, Meta's
              business verification and app review): the brand connects its own Meta ad account and
              boosts in one step inside Colyv, budget and dates chosen there, paid to Meta by the
              brand.
              | + useful within weeks, no outside wait | + the permission and its terms are on the
              record both sides trust | − step 1 leaves Colyv for Meta Ads Manager | effort M, then L
Option B:     API only: nothing until the company exists and Meta approves the app.
              | + one smooth flow | − months of waiting with nothing for brands | effort L
Recommended:  A (Erode Harish's choice): brands get the feature now, honestly labelled as done in
              Meta's own tool, and step 2 replaces the hand-off when Meta allows.
Risk & rollback: a creator's work boosted beyond what they agreed: prevented by the memo term
              (boosting allowed or not, and for how long) agreed before the work, and by Meta's own
              permission, which the creator grants and can revoke in Instagram. Undone by turning
              the feature off (GET /api/v1/features), which hides the step without losing records.
→ Approve A, B, or modify?
```

## What it needs

- **A memo term (backend, Adhi's area):** "may be boosted as a paid ad: yes or no, and for how many days", agreed with the rest of the terms and sealed with them. Today a memo has `usage_rights_days` (`docs/api/openapi.json`), which says how long the brand may use the content, not whether it may run it as a paid ad. This is a schema change and a request to Adhi, never worked around (section 0a rule 3).
- **The permission on the record (backend):** the creator's "Allow boosting", the code, and its start and end dates, as a deal-record entry, visible to both sides; the code shown only to the deal's brand.
- **Screens (step C-iii):** for the creator, "Allow boosting" with what it means; for the brand, the code and the steps; both with the dates.

## Rules it keeps

- **Constraint 1:** the brand pays Meta directly from its own ad account; Colyv never receives, holds or moves ad money, and no copy says otherwise.
- **Constraint 6:** whether a boosted post needs its own disclosure under ASCI's rules, and whether a click-accepted boosting term is a valid licence (the Copyright Act question already open in `docs/standards/legal.md`), are validation-pack questions: asked, never guessed.
- **The creator decides:** boosting is never on by default; declining it is as easy as allowing it (`legal.md` section 3.5).

## The twelve dimensions

| Dimension | Here |
|---|---|
| Quality | The memo term and the permission entry tested like every memo term (success, refusal, a term changed after acceptance refused); the screens to `frontend.md` section 14 |
| Novelty | Meta's own tools let a brand ask any creator for a code; ours ties the permission to an agreed, sealed term with its dates, so neither side can later dispute what was allowed. Competitors' versions not yet researched (B6) |
| Architecture | The deal domain (`deal_memo`): one memo term and one record entry. Step 2 adds an outside call to Meta (retry with backoff, never blocking a request, `CLAUDE.md` section 3). `docs/ARCHITECTURE_SCALE.md` unchanged |
| Research | Partnership ads, codes and permissions: [Cohley](https://www.cohley.com/blog/meta-partnership-ads-requirements), [Blip](https://withblip.com/blog/meta-partnership-ads-explained/), [Skaler](https://skaler.app/blog/meta-partnership-ads), [Elev8or on Creator Marketing Hub](https://www.elev8or.io/blog/meta-creator-marketing-hub); rights separate from Meta's permission: [Idukki](https://idukki.io/blog/instagram-partnership-ads-api-ugc-rights); all read 5 December 2026, all secondary |
| Security | The code is a credential for boosting one creator's post: shown only to the deal's brand, never logged. STRIDE: spoofing, a stranger using the code (shown to the brand only); tampering, a term changed after agreement (sealed record); repudiation, "I never allowed it" (the record); information disclosure, the code leaking (access check, no logs); denial of service, none new; elevation of privilege, a brand team member without the finance or campaign role boosting (team roles, D-148). Step 2's Meta tokens are a security gate of their own |
| Privacy and law | No new personal data in step 1 beyond the code. Step 2 holds a brand's Meta token: consent and the DPDP Act answered by the validation pack. `legal.md` sections on licences and ASCI touched |
| Trust and safety | A brand boosting work without permission: impossible inside Colyv without the term and the code; outside Colyv, Meta's own permission is the gate. A creator revoking in Instagram: shown on the deal |
| Performance | One memo field and one record entry: no new query per row; the budgets of `backend.md` hold |
| Design | Creator: one "Allow boosting" step on an agreed deal. Brand: the code, the steps, the dates. One call each |
| Business | Brands buy reach; creators earn from boost terms (a fee for paid use can be part of the memo). Revenue option C of D-213 (a fee for the tool) becomes possible in step 2. Cost: none in step 1 |
| Reliability | Step 1 has no outside dependency. Step 2: Meta down or a token expired means the boost waits, said plainly, never a silent failure; retries with backoff |
| Maintainability | Step 2 replaces step 1's hand-off without changing the term or the record, so the contract the apps use stays the same |
