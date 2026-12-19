# Proposal: build the website now from the approved Figma screens (D-223, D-224 and D-225 decided)

**For:** Adhi, to decide with Erode Harish. **Written:** 11 December 2026, in Erode Harish's session, at his request ("let us start coding the screens, and make it working website"). **Status:** options 1A and 3A approved by both founders (Erode Harish on 11 December 2026; Adhi relayed that day, then in his own session on 12 December 2026), recorded as D-223 and D-225 in `docs/DECISIONS.md`. Option 2A is decided as D-224 (13 December 2026): Adhi said yes with conditions (below), and Erode Harish's yes to them was relayed by Adhi. How his work reaches `main` was decided as D-230.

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
- **Option 2A: yes, with conditions** ("q2 yes but the tamil root"; "the landing page is our"; then "we can go with his colors but lets have ours too in there but not like forceful as there are color clashes", and "be strict with standards as well for him"). Decided as D-224 on 13 December 2026, Erode Harish's yes relayed by Adhi. The Heritage tokens come first, proposed with every changed value listed (`CLAUDE.md` section 0a rule 4).

D-224, as it landed:

D-224 is in `docs/DECISIONS.md` (13 December 2026), word for word as drafted here, with Erode Harish's yes (relayed) filled in.
---

## What happens on a yes

1. The decisions are written in `docs/DECISIONS.md` on `main` with their numbers, Adhi's words (or "relayed"), and `CLAUDE.md` section 0b's "where the order stands" updated in the same commit.
2. D-224 is on `main` (13 December 2026): the Heritage tokens first (below, approved 14 December 2026); then Brand: Deals, built to the guardrails above, shown to Erode Harish before the next screen.

Not reviewed by anyone else yet.

---

## The Heritage tokens (D-224 point 1), approved 14 December 2026

**Erode Harish approved this list in his session on 14 December 2026** ("Approve", to the proposal shown with every value). It reaches `main` as a pull request Adhi reviews (D-230).

**Every value, and what changed:**

| Token | Before | After | Why |
|---|---|---|---|
| The 28 Heritage Light colours (ground, surfaces, ink, lines, focus, the six state colours, the four seal colours, the nine accent colours) | `theme.light` plus `brand.burgundy.light` | **Unchanged** | Each of Figma's 28 "Heritage · Light" values converts to exactly the colour these tokens already give (0 differences, checked in session against the Figma file; the independent review checked the same 28 values, as listed here, against the generated tokens). Burgundy was already the default brand |
| `font.display` | Fraunces, Iowan Old Style, Palatino Linotype, Georgia, serif | **Plus Jakarta Sans, system-ui, -apple-system, Segoe UI, Roboto, sans-serif** | The face Figma and the website already draw (D-224) |
| `font` description | "Display serif for headlines only…" | "Display face for headlines and large figures (Plus Jakarta Sans…)" | The website uses it for amounts and figures too |

**A fault fixed with it, and what a person sees.** `apps/web/src/app/globals.css` fell back to `--f-sans` and `--f-numeric`, which the tokens dropped on 30 October 2026 (3bc70b5). A `var()` naming an undefined variable makes its whole declaration invalid, so since then **no page showed Inter or JetBrains Mono**: every page used the device's system face. Now it reads `--f-ui` and `--f-mono`, and **every page shows Inter for text and JetBrains Mono for codes and figures, the landing page included**. Proved by a unit test on the stylesheet's names (`src/lib/css-vars.test.ts`) and a browser test of the faces drawn (`e2e/fonts.spec.ts`), each seen failing with the old names.

**D-pending, for Adhi:** D-224 point 4 keeps the landing page as built and sends any change to it to both founders. This fix changes its text face from the system face to Inter (the face its build always loaded). Erode Harish chose on 14 December 2026 to keep the fix on every page and ask Adhi ("Every page, ask Adhi"). The pull request asks for that yes, with Lighthouse run as CI runs it on the landing page and sign-in. If Adhi says no, the three changed lines of `globals.css` are reverted, which leaves every page in the system face as before, and the rest of the change stands.

**Left out on purpose, each for the screen or step that needs it:**
- Figma-only colours (`bg/sage`, the wash, `highlight/lime`) and the lattice tile: added when a screen being built needs one. Figma's `highlight/lime` and the code's `--c-highlight` (the pink `accent-soft`) share a name for different colours; the Figma name changes when Figma follows the tokens. The tokens' `accent-ink` has no Figma variable yet.
- The type scale still carries values tuned for a serif display (weight 500, line height down to 0.98); the website draws display at 600. To be compared with Figma's text styles, with radii, spacing and shadows, before the first screen relies on them.
- The Flutter app's Dart tokens carry no font families (its face is set by hand); named until the apps' framework is decided.
- Leftovers of the green look: the browser bar colour (`themeColor` in `layout.tsx`), raw shadow values in `globals.css` and two "deep green" comments. Proposed as the next small piece.
