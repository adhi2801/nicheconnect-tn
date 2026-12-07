# Proposal: Figma as the design tool, and design work for B2 started beside B1 (D-216)

**Status: approved, option A, as D-216 (7 December 2026): Erode Harish's yes on 5 December 2026, Adhi's on 7 December 2026.** What follows is the proposal as written. Its original status line: Written 5 December 2026 in Erode Harish's session, for Adhi's yes (`CLAUDE.md` section 0b rule 2: the look and the order of work belong to both founders). Nothing is designed in Figma until both founders' yes is recorded in `docs/DECISIONS.md` on `main`; until then this is "D-pending" (section 0b rule 3). Erode Harish approved the plan below in his session on 5 December 2026. **Not reviewed by a second person.**

**For:** both founders, to decide. **Read with:** `CLAUDE.md` sections 0a, 0b and 5; `docs/standards/frontend.md` sections 8 and 8a; `docs/standards/ux.md` section 2; `docs/research/TAMIL_DESIGN_ROOTS.md`.

## The decision

```
DECISION NEEDED: Figma as the design tool, and look directions designed now for B2's tests
Context:      Erode Harish bought Figma (Professional plan, one Full seat, 5 December 2026) and
              connected it to Claude Code. Section 0b puts the look (B5) after the interviews
              (B2), and B2's five-second tests need designs to show: 10 brand owners and 10
              creators per direction (ux.md section 2). People take weeks to reach, so the
              designs they react to are on the critical path of B2.
Option A:     Figma is the design tool. Its variables and components are generated from the code's
              token source (frontend/tokens/tokens.json, W3C format), never edited by hand. Work
              starts now, beside B1, on: (1) the design system in Figma from code; (2) two or three
              look directions (a landing page and one product screen each) as B2's test material.
              Journeys (B4, B5) and building (step C) keep their place in the order.
              | + B2's tests have their material when the interviews start | + one source: code feeds
              Figma, so they cannot drift | + designs reviewable by both founders before any code
              | − a second place to keep in step with the code | − a tool cost | effort M
Option B:     No design tool: the look directions are coded prototypes only (as D-141 and ux.md
              section 1 now say), made in step B5.
              | + one place only | − B2's tests wait for coded prototypes, or run without a look
              | − slower to iterate a direction than in a design tool | effort M to L
Option C:     Figma used freely, designs drawn by hand, code follows the designs.
              | + fastest to draw | − two sources that drift; the token rule of frontend.md
              section 8 broken | effort S, then rework
Recommended:  A, because it puts B2's test material on time without breaking the order of work or
              the single token source, and the look is still chosen by both founders from tested
              directions (section 0b, B5), coded before it is final (ux.md section 1).
Risk & rollback: Figma drifts from the code: prevented by generating Figma from tokens.json and
              checking the variables against it before each review; undone by deleting the Figma
              file, since nothing in the repository depends on it. The tool cost stops when the
              seat is cancelled. A direction that copies an outside product: refused (rule below).
→ Approve A, B, C, or modify?
```

## The steps, if A is approved

1. **Connect** (done 5 December 2026): Claude Code's Figma connection signed in; the account has a Full seat on a Professional plan, which Figma requires for writing designs ([Figma, "Write to canvas"](https://developers.figma.com/docs/figma-mcp-server/write-to-canvas), read 5 December 2026). One private Figma file for Colyv, shared with both founders.
2. **The design system, from code.** The 125 tokens of `frontend/tokens/tokens.json` become Figma variables (light and dark modes); the components the website has become Figma components in every state `frontend.md` section 8 names (default, pressed, focus, disabled, loading, error, empty). Figma's own token import is incomplete for composite tokens ([DEV Community, "Even Figma isn't sure about its own design tokens"](https://dev.to/slafleche/even-figma-isnt-sure-about-its-own-design-tokens-4mko); [Figma forum, native variable export](https://forum.figma.com/ask-the-community-7/native-variable-export-feature-47831); read 5 December 2026), so the variables are written by Claude from the file and checked against it, not imported by hand.
3. **Two or three look directions for B2**, each a landing page and one product screen at 360 px and desktop, light and dark, every visual choice traced to a root in `docs/research/TAMIL_DESIGN_ROOTS.md` (frontend.md section 8a). Candidates, for both founders to choose from before any is drawn: the temple landing `main` has (D-155, D-164); a calmer SaaS direction; one between them. Shown to people in B2's five-second tests, with the counts ux.md section 2 sets; both founders choose from the results (B5).
4. **Journeys and building keep their place:** B4 (requirements per journey), then B5 (each journey's flow in Figma, all five states), then step C (built from the designs, one journey at a time, every check of section 0a rule 2, each screen approved by both founders).

## Rules for the Figma work

- **The code is the source.** Figma's variables come from `tokens.json`; a colour or size changed in Figma is changed in `tokens.json` first and regenerated (frontend.md section 8: one token source).
- **Nothing copied** from an outside product's look (section 0a rule 4); references are named, and differences said.
- **No photographs** (D-142); sample data only, labelled as sample, never a real person's name or number.
- **Words** in designs are placeholders for the message catalogue (frontend.md section 7); the four banned money words never appear.
- **Private file**, both founders as editors; the file's link is not posted anywhere public.

## The twelve dimensions

| Dimension | Here |
|---|---|
| Quality | The variables are checked against `tokens.json` before each review; each design is checked against frontend.md section 14's list before it is shown; designs are judged by both founders, and the look by B2's tests |
| Novelty | Not a product feature. The method differs from the common two-way sync between a design tool and code: Figma is generated from the code's W3C token file only, so the two cannot drift. How other teams do it is not researched here, and is not claimed |
| Architecture | No code changes. A design tool outside the repository; nothing in the repository depends on it. `docs/ARCHITECTURE_SCALE.md` unchanged |
| Research | Figma's seat rule for writing, its token import gaps and its price, each linked above with the date read. The price (about USD 16 a seat a month billed yearly, or USD 20 monthly, before GST) is from a secondary source ([Xflow](https://www.xflowpay.com/blog/how-to-pay-for-figma)), not confirmed on Figma's own page |
| Security | The Figma account holds no secrets and no customer data. STRIDE: spoofing, an outsider in the file (private file, named editors only); tampering, a design changed unseen (Figma's version history); repudiation, who changed what (the same); information disclosure, a public link (none made); denial of service, Figma down (no build depends on it); elevation of privilege, a viewer made editor (the admin, Erode Harish, alone grants it) |
| Privacy and law | No personal data: sample data only. No `legal.md` section touched beyond dark patterns (section 3.5), which the designs are checked against |
| Trust and safety | Designs show `text_flags` warnings and the safety lines where screens need them (ux.md section 5 and 6), so they are not designed out |
| Performance | None at design time; the budgets of frontend.md section 4 bind when screens are built (step C) |
| Design | This is design: one design system and the directions B2 tests; the look chosen by both founders |
| Business | B2 on time; designs both founders can review before code is written. Cost: one Full seat (above), and Figma's AI writing tools free during their beta, usage-based later ([Figma, "Write to canvas"](https://developers.figma.com/docs/figma-mcp-server/write-to-canvas)) |
| Reliability | Figma down or the seat lapsed: the design work pauses; nothing in the product or the build depends on it. Figma's version history restores a changed file |
| Maintainability | One rule, code first, keeps the file in step; Figma's Code Connect maps components to the code later, once components are rebuilt in step C |

## What this does not decide

The look itself, the directions to test, the order of B (only that B2's material is made beside B1), the platform decisions (Flutter or Expo), and any frontend build: each stays with both founders, in its place in the order.
