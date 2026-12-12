# Proposal: build the website now from the approved Figma screens (D-223 and D-225 decided, D-224 held)

**For:** Adhi, to decide with Erode Harish. **Written:** 11 December 2026, in Erode Harish's session, at his request ("let us start coding the screens, and make it working website"). **Status:** options 1A and 3A approved by both founders (Erode Harish on 11 December 2026; Adhi relayed that day, then in his own session on 12 December 2026), recorded as D-223 and D-225 in `docs/DECISIONS.md`. Option 2A is held as D-224: Adhi said yes with conditions (below), which await Erode Harish's yes. How his work reaches `main` was decided as D-230.

## Why this comes up now

- Erode Harish has designed the website's signed-in screens in Figma under D-216: 43 creator screens and 42 brand screens on the pages "Colyv · Creators" and "Colyv · Brands", plus the landing and pricing pages (proposed). He approved each one himself, screen by screen. His decisions are in `frontend/design/DESIGN_DECISIONS.md` (HD-012 to HD-031).
- He reports that Adhi approved the designs he showed him (HD-013, relayed). That yes is not yet written as a decision on `main`, so it does not count yet (section 0b rule 2).
- The order of work (D-212) puts new screens in C-ii and C-iii, after step B, and B has not started. `docs/standards/frontend.md` section 14 asks every screen to be designed in light and dark; Erode Harish chose light only on 5 December 2026.
- He now wants the screens coded into a working website, with every later page designed in Figma first and then coded (HD-028).

Three things to decide (a fourth, how the work reaches `main`, was added in Adhi's answer below: D-230). Each is the founders' call, not Claude's.

---

```
DECISION NEEDED (1 of 3): build the website before step B is finished
Context:      85 approved screens exist in Figma; code for new screens waits on B (D-212).
Option A:     Build now, as an agreed exception to D-212, while B runs beside it
              | + the website moves; real screens to test with people in B2
              | − the look is not yet tested with people (B2, B5); some screens may be redone | effort L
Option B:     Keep the order: B1 to B5 first, then code
              | + follows the plan exactly
              | − no new screen code for weeks | effort none now
Recommended:  A, with the guardrails below, because the designs are ready and tested code
              beats untested pictures as B2 material.
Risk & rollback: rework if B's findings change a screen; screens are built from one token
              source and shared components, so a changed look is a token and component change,
              not a rewrite. Nothing reaches users before launch.
→ Approve A, B, or modify?
```

**Guardrails if A is chosen** (none of the bar is lowered):
1. Every push still passes section 0a rule 2: all eight local checks, every screen to `frontend.md` section 14, WCAG 2.2 AA, every string in the catalogue, every field in `docs/api/openapi.json` (a missing field is a request to Adhi), the independent review fixed. Erode Harish's work reaches `main` as pull requests Adhi reviews and merges (D-230, which replaced "no pull requests" here).
2. The look is labelled working, not final, until B5. B1 and B2 start alongside, as D-212 orders.
3. One journey at a time, each screen shown to Erode Harish before the next: brand first (Deals, a creator, Find creators, invite, Inbox), then creator.
4. A screen's empty, loading, error and partial states are drawn in Figma before or with its code (`frontend.md` section 5); they are not drawn yet.
5. Pull request #149's work is rebuilt to these screens (C-ii), not merged as it is.

---

```
DECISION NEEDED (2 of 3): the look the build uses
Context:      The Heritage look (maroon, cream, the lattice on every box, Plus Jakarta Sans) is
              approved by Erode Harish and, relayed, by Adhi; it is not recorded on main.
Option A:     Record it as the working look for the build, final at B5 after the five-second tests
              | + one look to build against | − may change after tests | effort S
Option B:     Do not record it yet; build waits | + nothing to undo | − decision 1A cannot start | effort none
Recommended:  A, because decision 1A needs a look, and B5 still has the final word.
Risk & rollback: if tests pick another direction, tokens.json and the components change.
→ Approve A, B, or modify?
```

Adhi's own words, or Erode Harish relaying them marked "relayed", go into the decision entry.

---

```
DECISION NEEDED (3 of 3): dark mode
Context:      frontend.md section 14 asks for light and dark on every screen; Erode Harish chose
              light only on 5 December 2026. Until the founders decide, the stricter rule stands.
Option A:     Light only for the pilot; amend frontend.md section 14 to say so; dark added later
              from the same tokens | + half the design work now | − people who prefer dark wait | effort S
Option B:     Draw and build dark for every screen before launch
              | + meets the standard as written | − about 85 more screens to design | effort L
Recommended:  A for the pilot, because the tokens already allow a dark theme without a rewrite and
              WCAG 2.2 AA does not require one. Erode Harish's earlier choice also points this way.
Risk & rollback: adding dark later is a token and screenshot job; nothing to undo.
→ Approve A, B, or modify?
```

---

## Adhi's answer, 12 December 2026

Given in Adhi's own session, after reading Erode Harish's note "Colyv: approval for Adhi, building the website from Figma":

- **Option 1A: yes** ("q1 yes"). Recorded as D-223.
- **Option 3A: yes** ("q3 yes"). Recorded as D-225.
- **How Erode Harish's work reaches `main`: B**, pull requests Adhi reviews ("q4 yes"). Recorded as D-230.
- **Option 2A: yes, with conditions** ("q2 yes but the tamil root"; "the landing page is our"; then "we can go with his colors but lets have ours too in there but not like forceful as there are color clashes", and "be strict with standards as well for him"). Held as D-224 until Erode Harish says yes to them. Until D-224 is on `main`, no screen code is written in the Heritage look and `frontend/tokens/tokens.json` does not change (`CLAUDE.md` section 0a rule 4); the screens' missing states and 360 px versions are drawn in Figma meanwhile, and the standards bind as written.

D-224 in full, as it will land on Erode Harish's yes (his words and the date filled in then):

> **D-224: The Heritage look is the working look the signed-in website is built in, final at B5**
> - Approved by: both founders. Erode Harish chose the Heritage look in Figma (5 December 2026 onward, HD-012 to HD-031) and approved option 2A on 11 December 2026. Adhi said yes to 2A in his own session on 12 December 2026, with the conditions in points 2 to 5 (his words above). Erode Harish's yes to those conditions: his words, and the date.
> - Context: D-223 needs one look to build against. The Heritage look, as the Figma file "Colyv" draws it: maroon and cream, gold lines, the brand kit's lattice, the open-c Colyv logo, Plus Jakarta Sans for display and Inter for text. It was drawn in Figma before the tokens, against D-216 point 1; point 1 below restores the order. `frontend/tokens/tokens.json` on `main` still holds an earlier look (warm stone and paper; Fraunces and Inter).
> - Options considered: A) record it as the working look with Adhi's conditions, final at B5 after the five-second tests; B) do not record it, which stops D-223's screen code.
> - Chosen: A, with the conditions.
> - Reason: D-223's screens need a look; B5 keeps the last word; the Tamil roots are the brand's soul and stay in every screen.
> - Consequences / follow-ups:
>   1. The first piece of D-223's build brings the Heritage values into `frontend/tokens/tokens.json`, the single token source (`docs/standards/frontend.md` section 8; D-216 rule 1), proposed with every changed value listed before it is built. Figma's variables then follow the tokens.
>   2. **Colour: the Heritage colours stand**, gold lines and maroon included (Adhi: "color alone alright"). Where one departs from a colour rule of `docs/research/TAMIL_DESIGN_ROOTS.md` (sections 5, 7 and 12.14) or `docs/standards/frontend.md` section 8a's line on gold and deep red, the screen's design notes say so; there is no vote case by case. Section 8a's line is amended to say this in the same commit. Raised gold as a material (the 3D seal, a sealed record's relief) stays only on what cannot change: the sealed record, the seal, a confirmed payment.
>   3. **Only colour gives way.** Every other rule of the roots holds as written. Pattern stays quiet and is never wallpaper, so the lattice is not on every box (sections 3 and 8). The roots stay in every screen through their elements and moments: the kolam (the seal, the loading grid, the line that draws itself when a deal is sealed), the nodding doll at agreement, bronze, the silk border on the memo card, quiet Athangudi tile geometry, the palm-leaf timeline, lamplight. Every screen names the root behind each visual choice (`docs/standards/frontend.md` section 14). Rules 0 (a SaaS product first), 1 (no deity or sacred mark) and 6 (no lotus, saffron or orange) never bend.
>   4. **The landing page stays as built** on `main`: the turning temple (D-155, D-164). The Heritage look and the Figma screens are for the signed-in product; Erode Harish's Figma landing and pricing pages do not replace it. A change to the landing page is proposed to both founders (`CLAUDE.md` section 0b rule 2).
>   5. **Every frontend session holds it.** In the same commit, `CLAUDE.md` section 0a rule 2 adds: "every screen names the Tamil root behind each visual choice; the Heritage colours stand and every other rule of the roots holds (D-224)", so Claude refuses a screen that names no root, in Erode Harish's sessions and in Adhi's alike.
>   6. If B5's tests choose another direction, the tokens and the components change; screens built from them follow.

---

## What happens on a yes

1. The decisions are written in `docs/DECISIONS.md` on `main` with their numbers, Adhi's words (or "relayed"), and `CLAUDE.md` section 0b's "where the order stands" updated in the same commit.
2. Once D-224 is on `main`: the Heritage tokens first, proposed with every changed value listed; then Brand: Deals, built to the guardrails above, shown to Erode Harish before the next screen.

Not reviewed by anyone else yet.
