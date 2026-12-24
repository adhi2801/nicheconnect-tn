# Harish's design decisions

**What this file is.** The frontend design decisions Erode Harish has made, in his own words where he gave them, newest last. Nothing here is softened or "improved" after he said it. A decision is changed only by a newer entry from him. Where one of his decisions meets an earlier rule (a `docs/DECISIONS.md` entry, `frontend/tokens/tokens.json`, `docs/standards/frontend.md`), the entry names the rule so nobody has to guess which one stands.

Started 27 November 2026. Earlier choices he made in sessions before this file existed are in the session notes, not here, and are added only when he confirms them again.

**Brought to `main` on 12 December 2026** from the branch `feature/website-structure`, with D-223 and D-225 (D-224, the look, decided on 13 December 2026). Two things to know when reading it: HD-001 to HD-011 name decision numbers the branch gave itself (D-206 to D-213 there), which main's numbering replaced under D-212; read them as the branch's labels, not as main's entries of the same number. And a design decision here binds the build only where `docs/DECISIONS.md` on `main` records both founders' yes; from HD-012 on, the screens are in Figma (file "Colyv", pages "Colyv · Creators" and "Colyv · Brands"), and D-223 makes them the screens the website is built from, in the look D-224 records once it lands. Since D-230 his work reaches `main` as pull requests Adhi reviews; HD-010's "straight to `main`" is replaced by it.

---

## HD-001: Launch the website first, at billion-dollar quality

- Date: 2026-11-27
- His words: "first our target is to launch the website and we gonna work on the website for now....and the app looks like it is made for some 1000-3000 rupees.....i want our website to look like bilion dollor website"
- What it means: the website is built and launched before the phone apps. The signed-in screens built on 25 and 26 November (D-206) do not meet his bar for the look.

## HD-002: Structure first, design later, in slots that change nothing else

- Date: 2026-11-27
- His words: "first we will do every page and its architect and just leave space to fill the aesthetic designs we have planned....but for now the website should be made in a way that i can add designs in upcoming days which wont affect the website and its looks in any way"
- What it means: every page is built now as structure: what it shows, in what order, its layout and every state. Each place a planned design goes is a reserved space of fixed size. A design added there later must not move or restyle anything outside that space. The plan is `frontend/design/website-plan.md`.

## HD-003: "The website" is the public site and the signed-in product together

- Date: 2026-11-27
- He chose: "Public site + product". The public pages (home, for creators, for brands, how it works, trust and safety, about, legal, sign in, public Passport) and the signed-in product for creators and brands, all designed as one desktop-first website, with no app-style tab bar.

## HD-004: An Apple-calm neutral look until the designs are added

- Date: 2026-11-27
- He chose: "Apple-calm neutral". Near-white and near-black, one refined typeface, large type, generous space; empty design slots shown as quiet placeholders. The warm colours return when he adds the designs.
- Meets an earlier rule: `frontend/tokens/tokens.json` says "never a plain white ground (white is mourning, TAMIL_DESIGN_ROOTS.md section 7)". He was shown this rule when choosing. The neutral look therefore uses an off-white ground, not pure white, and the rule's text in `tokens.json` is updated to say the warm ground returns with the designs. D-141 (Adhi: "should stand like a SaaS site, look SaaS") is consistent with this choice. Adhi is to be told.

## HD-005: Keep the creator journey's working code; redo its look

- Date: 2026-11-27
- He chose: "Keep logic, redo look". The logic, the backend wiring and the tests of onboarding, Discover, campaign, apply and My applications (D-206, D-207) stay; their layout and look are rebuilt inside the new website structure.

## HD-006: Each screen is shown and approved before the next

- Date: 2026-11-26
- His words: "show me each screen and get approval before creating next page"
- What it means: one page at a time, shown at phone and laptop widths, and the next page starts only after his yes.

## HD-007: The look of the dashboard and every page follows the COREHR reference

- Date: 2026-11-28
- His words: "i want the dashboard to look like this and every page in the standard" (with the Dribbble reference "Dashboard Mockup, Data Dashboard, Design by Saddam", saved in the session's images folder as 3.png).
- He chose: restyle Home first, then build the dashboard (Today); and a soft mint-to-cream tint as the site's background (not plain off-white, not the iridescent swirl).
- What it means: white rounded cards in a bento grid on the soft tint; near-black for the main button and the current menu item; lime as the highlight (badges, round arrow buttons, status tags, progress); sage green for one tinted card and charts; a centred pill-shaped top menu; large light-weight numbers and headings with small quiet labels. Dotted bars, the tick-mark ring, the split progress bar, round-check lists and tables with status pills are the dashboard's parts.
- Refines HD-004 (Apple-calm neutral): the near-white and near-black base stays; lime and sage are added to it. A style reference only: no names, assets or layout copied one-to-one.
- Meets earlier rules: D-142 (nothing is a photograph): the reference's photo card becomes a design slot and people show as initials. The reference's faint grey text is made darker so body text still meets 7:1 (`frontend.md` section 6).

## HD-008: Both roles get a dashboard; performance and campaign facts visible to both

- Date: 2026-11-28
- His words: "i need both the creator and brand to have dashboard. The brand should be able to view the collab status and the insights of the reel or post performing which is posted by the creator or posted in colab... and every information about the campaign and ongoing campaign should be able to be viewed by both creator and brands... i have already given you a dashboard look previously for reference it is in our file already the yellow one... just change its colour tone and use the reference i gave you now and that one and make a new one out of these... and it shouldnt spoil the aesthetics of the website"
- He chose: performance from the numbers read from creators' screenshots, honestly labelled ("Screenshot numbers now"), and "Yes, build it" to `frontend/design/dashboard-plan.md`.
- Order: Today for the creator and the brand, then the campaign page for both roles; one page at a time (HD-006).

## HD-009: The brand side must not look empty: campaigns, collaborations and reel insights, interactive

- Date: 2026-11-28
- His words: "brands side of the web looks empty...it also needs dashboard to view the information about ongoing campaign and about the engagement of the reels and insights if the reel that colabed with the creator....it should be very interactable and looks very professional and aesthetic"
- What it means: the brand's Campaigns page and a campaign page (overview, creators and collaborations, and insights of the posts: engagement, with a click-through for each post) are built next, interactive, in the merged look. The brand's Today gets the same switchable insights and a guided first-steps card in place of an empty look.
- Data limit unchanged (HD-008): numbers are what the creators' screenshots said, labelled so; engagement is calculated from them and says it is.

## HD-010: The dashboards and the brand's campaign pages are approved, and become the frontend on main

- Date: 2026-11-28
- His words: "localhost 3200 is perfect lets fix it.....push that to the git and let that be updated frontend as of now"
- What it means: approved as shown in the sample-data preview: the creator's and the brand's Today, and the brand's Campaigns and campaign page (Overview, Creators, Insights). They go to `main` now (main's D-204: straight to `main` once the gates and the independent review have passed).
- Not approved yet, so not claimed: Home in the new look (asked twice, no answer yet), creating a campaign, and the creator's own view of a campaign.

## HD-011: Deals as a calm, collapsible tracker, and each deal as a "mission"

- Date: 2026-12-03
- His words (the full brief, kept): "Redesign the Colyv 'Deals' page to replace the cluttered 5-column Kanban board with a clean, collapsible, mission-driven campaign tracker for both Brands and Creators. 1. Collapsible Stage Headings (Zero Clutter): replace the horizontal columns with clean, full-width collapsible stage bars: Memo sent, Agreed, In progress, Payment, and Finished. When collapsed, each stage bar displays only: stage name, short subtitle, deal count, and a highlighted action pill when needed (e.g., '1 needs you'). Clicking a stage smoothly expands it to reveal the deals inside. Keep the top filter pills (All, Needs you, Waiting on others) and tuck Closed deals into a subtle collapsed row at the bottom. 2. Separate Campaign Tracking: Brand view: group and isolate everything by Campaign (clean campaign tabs or selectable campaign containers) so a brand tracks each campaign's creators, deliverables, and status separately. Selecting a campaign shows its overall progress plus the collapsible stages for its creators. Creator view: keep each brand collaboration cleanly isolated inside the expanded stages, showing brand name, campaign title, payout, due date, and turn status ('Your move' vs. 'Waiting on brand'). 3. 'On a Mission' Campaign Progress: clicking any campaign opens a focused Mission Tracker (slide-over drawer or detail view) that makes completing the campaign feel engaging and rewarding rather than transactional. Show a visual Mission Path & Progress Bar across clear checkpoints: Memo Sent, Terms Agreed, Draft Submitted, Approved & Live, Direct Payment Confirmed, Sealed & Finished. Highlight the Current Mission Objective with one clear primary action button, a due-date countdown, crisp checkmarks on completed stages, and a clear alert banner if a dispute is open. Use smooth, lightweight animations for stage expansion, progress bar fills, and milestone completions. 4. Keep the interface clean, airy, and high-contrast; no dense side-by-side card clutter. Move the Payments ledger into a separate tab or collapsible section."
- He chose: "Redesign now, actions next": the primary button shows its action labelled "Coming next" in this pass; the actions are wired one per step in the following passes, each shown to him. He also chose to see each screen as soon as it is built, with the slow checks running during his review ("Yes, show first"), and to decide about Figma later.
- What followed: the first build used collapsible stage bars. He was not satisfied: "i wnt the user to understand just by looking it and also it shouldnt compromise in the aesthetcs of the page". Offered three other layouts, he chose **"Pipeline + list"**: the whole pipeline in one bar, then one list ordered by what needs you, with mini progress on each row. On that build he asked: "i want this to be aligned...and the whole page looks like it is made with very low budget i want it to look like a bilion dollor website with no compromisse in ui ux design!", then "far better but even you can work on it lil more to bring out like a perfect page with best ui ux design". The result he approved (3 December 2026): one summary card with three figures and a slim pipeline, a list whose columns all line up with their headings, a lime pill naming the reader's own move, quiet grey for what waits on others, late dates in red, and on a phone equal stage columns and a dot for "yours". Recorded in D-213.
- Then (4 December 2026), told by the independent review that "Draft submitted" ticks on the creator's finished work and that nothing in the API says a post is live, he chose **"Work submitted / Work approved"** over keeping his first words. The other four checkpoints keep his names.

## HD-012: The brand's Deals page is made simple for brand owners: things to do first, then everything else by campaign

- Date: 2026-12-10
- Where: Figma, file "Colyv", page "Colyv · Brands", screen "Brand: Deals" (node 300:1095). Heritage light, web, sample data.
- His words: "actually it looks very clumsy and the brand owners are the people who dont have much knowledge on these,so i want everything very user friendly for brands,so please change it and make it user friendly and easy to use"
- What came before: a copy of the creator's Deals page for the brand (figures, a pipeline with a Draft stage, a list with progress dashes), then campaign tabs added because HD-011 asks for the brand's Deals to be grouped by campaign. He called that "very clumsy".
- He chose, from two layouts: **"To-dos first"**: a "You have 3 things to do" card, one plain sentence and one button for each job (Look at the draft, See the post, I've paid); then "Everything else", grouped under each campaign's name, each row saying in plain words what is happening, when, and the fee; finished and closed deals folded into one line. One "Show: All campaigns" dropdown replaces the tabs, and that is how HD-011's grouping by campaign is now met. The pipeline bar, the progress dashes and the summary figures are gone from this page.
- He chose the main button's words: **"Hire a creator"** in place of "Send deal memo", and asked for the same words on Brand: Today ("Approved, also fix Today"). The deal memo still exists inside, explained on the next screen.
- Also chosen on the way: the brand's to-do count matches Brand: Today (3); a payment not due yet is not counted as a to-do.
- Not decided here: the other approved screens that still say "deal memo" ("Brand: Write a deal memo"); the empty, loading and error states, the phone width and dark, which are not drawn; the look itself, which still needs Adhi's yes (`CLAUDE.md` section 0b rule 2).

## HD-013: Adhi approved the frontend designs Harish showed him (relayed)

- Date: 2026-12-10
- His words: "aadhi approved everything i showed im the frontend designs"
- Relayed: Adhi's yes was given to Harish, not in a session here, and is recorded as relayed (`CLAUDE.md` section 0b rule 2 allows a relayed yes once it is written in the decision's entry, marked so).
- Not stated: which screens and which day Harish showed Adhi. Taken here to mean the Figma designs (pages "Colyv · Creators", "Colyv · Brands", "Colyv · Website (proposed)") as they stood when shown.
- Still owed: an entry in `docs/DECISIONS.md` on `main`, numbered there, so the look counts as both founders' decision (`CLAUDE.md` section 0b rule 3). Step B5 of the order of work also asks for the look to be tested with people before it is final; this approval does not replace that.

## HD-014: The brand's view of a creator: calm, with honest trust details

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: A creator" (node 310:1138). Heritage light, web, sample data.
- His words, in order: on the first build (eight cards of detail): "looks very clumsy again with soo many details here and there, i want it aethetic, you were doing it fine before but now too many changes and it is loosing its aesthetics, dont negotiate that, billion dollor company mindset". On the calm rebuild: "addd some details which will gain the trust among the brand". Then: approved.
- What he approved: one main card (the creator's name, one line, a one-line bio; three trust badges: "Instagram checked", "Ad labels confirmed", "Nothing late now"; four facts in a 2 × 2 grid: delivered on time, Instagram followers, time to answer an offer, brands' average score; buttons Invite to a campaign, Save, and a ⋯ holding report and block) with the creator's Passport card beside it; below, "What brands say" (two quotes from brands after finished deals, brands' names private) beside "Prices" (three lines).
- Rule it sets for later screens: aesthetics first; few details, lots of space; trust shown through facts the API really sends, never invented. Copy uses the creator's name, never "her" or "his".
- Data: every item is in `docs/api/openapi.json` (media kit, delivery record, feedback figures and notes, response times, the Instagram connection). "Ad labels confirmed" is the creator's own statement (`disclosure_confirmed_share`), not a check by Colyv.

## HD-015: Inviting a creator is one calm panel: which campaign, an optional note, what happens next

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: A creator · invite to a campaign" (node 316:1163).
- He approved, as shown: a panel from the right (the "Mark as paid" pattern) with the brand's open campaigns (budget and closing date; a campaign the creator is already on is greyed with the reason), an optional note, three plain lines on what happens next, and Send invitation / Back. No fee in the invitation: the API's invitation is the campaign and a note; the fee comes in the offer after the creator says yes.

## HD-016: Finding creators: say it in your own words, calm cards, and the Passport pops up over a blurred page

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screens "Brand: Find creators" (node 317:1190) and "Brand: Find creators · Passport open" (node 318:1252).
- What was shown first: one large search box taking a plain sentence ("fashion creators in Coimbatore under ₹10,000"), "We read this as" with each understood word as a chip the brand can drop, then calm cards (name, what they make and city, a one-line bio, "From ₹…", Instagram followers with "Checked" or "Their number", "Busy until …").
- His words on it: "just give view passport in the box and if user clicks it passport should pop up and rest of the screen will get blurred in the background". Then: approved.
- What he approved: a full-width "View Passport" button at the bottom of every card; pressing it shows the creator's Passport card large in the centre over the blurred, dimmed page, with a round close button and one quiet link under it, "See … full profile". The card's own "Work with …" opens the invite panel (HD-015); no second button row.
- Data: the search reads the sentence with `GET /creators/search-reading` (fixed rules, nothing guessed) and searches with `GET /creators`; every card field is in the search result, so no extra call per card. The API gives no total, so the heading has no count.

## HD-017: Answering a creator who asked to change the offer: their words, fee and date, send again

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: Deals · creator asked to change the offer" (node 320:1291).
- He approved, as shown: the request is the first to-do on Deals ("See what … asked"); a panel shows the creator's message in their own words, two fields (Fee, Ready by) each with what the offer said before, three plain lines (everything else stays; the creator can say yes, ask again or say no; nothing changes until they say yes), and Send the new offer / Keep my offer, with a quiet "End this offer instead".
- Data: the API's change request is a message (`POST /deal-memos/{id}/request-change`, `change_request_message`); the brand edits the memo (`PATCH /deal-memos/{id}`) and sends it again, or cancels it. No answer deadline is shown, because none was confirmed in the API.

## HD-018: The Inbox is a chat: one conversation per deal, quick replies, and typing

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: Inbox" (node 321:2759).
- His words on the first build (a list of updates, which also had a row overlapping the next heading): "look at this what the fuck is this what happened to you....make it proper and i want the inbox to be like a chat area too where they can send pre curated updates and chats and even they can type on their own and make it look lil aesthetic...it looks like shit". Then: approved.
- What he approved: two panes in one card. Left, the chats, one per deal, with "Colyv updates" (reminders) on top; each row the creator, campaign, last message, time, unread dot. Right, the open chat: header with "Open the deal"; bubbles (the creator's soft, the brand's maroon); deal events inline (a small label, or a card with one button for things to answer); quick replies ("Sounds good", "Let me check and come back", "Can we keep the fee?", "Thank you!"); a typing box and Send; a line that every message is saved to the deal's record and Colyv never asks for a UPI PIN or login code.
- Data: messages are the deal's notes (`GET`/`POST /deal-memos/{id}/notes`: plain, at most 1,000 characters, sealed onto the record, from the memo being sent until the deal ends; `text_flags` warn about money requests and contact details). Quick replies are ready-written notes, frontend only. Not possible in the API: a chat before an offer is sent (for example after an invitation is accepted); that would be a request to Adhi.

## HD-019: The brand's Me menu

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: Me menu" (node 323:2798).
- He approved, as shown: the Creator: Me menu card for the brand, opening from the brand's name in the sidebar: the brand and "Brand account"; the plan (Growth, ₹999 a month + GST, renews, Change plan); Your website (Verified), About your brand, Team, Saved creators; Account, Help & support, Sign out.

## HD-020: A creator with no record yet is shown honestly, never as zeros

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: A creator · new on Colyv" (node 324:1443).
- He approved, as shown: the creator page for a new creator: "Instagram checked" and "New on Colyv, Nov 2026" as badges; facts in words where there is no record ("First deal ahead: No finished deals yet. That says nothing good or bad."; "Not yet: time to answer an offer shows after 5 offers"; "Not yet: brands' scores show after 3 finished deals"); "No words from brands yet." Thresholds are the API's (5 examples for response times, 3 answers for scores); below them the API says not enough to say, never zero.

## HD-021: When nothing matches a search: say what was not read, and offer the next step

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: Find creators · nothing matches" (node 325:1465).
- He approved, as shown: the words read as chips; one quiet line naming any word that could not be used ("We couldn't use 'vegan', so nothing was guessed from it"), from the API's `unread`; a calm card with the kolam, "No creators match all of that yet", and three ways on: Search all of Tamil Nadu, Drop the price, Start a campaign.

## HD-022: After inviting: a calm banner with Undo, and the button becomes a status

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: A creator · invitation sent" (node 326:1487).
- He approved, as shown: an inline dark banner under the back link ("Invitation sent to … for …. … is told now and answers in one tap." with Undo); the Invite button replaced by a status ("Invited to … · waiting for …") and a quiet "Withdraw invitation" (`POST /applications/{id}/withdraw-invitation`). The answer arrives in the Inbox's "Colyv updates" (HD-018). A floating toast over the top bar was tried first and moved inline so nothing is covered.

## HD-023: Saved creators: the brand's own named lists, with the same calm cards

- Date: 2026-12-10
- Where: Figma, page "Colyv · Brands", screen "Brand: Saved creators" (node 327:1515).
- He approved, as shown: "Your own lists. Creators are never told they're on one."; lists as chips with counts and "+ New list"; the open list's name with Rename and Delete list; the Find creators cards (HD-016) with when each was saved and their delivery record ("Delivered 11 of 12 on time", or "New on Colyv, no record yet"); View Passport on every card.
- Data: `GET /creator-lists` (at most 50 lists, creators not told), `GET /creator-lists/{id}/creators` (search facts, the delivery record and `saved_at`), rename and delete by `PATCH`/`DELETE /creator-lists/{id}`.

## HD-024: The creator's Inbox is the same chat as the brand's

- Date: 2026-12-11
- Where: Figma, page "Colyv · Creators", screen "Creator: Inbox" (node 136:1170), replacing the earlier list.
- He approved, as shown: the layout of HD-018 for the creator: chats with brands, one per deal, "Colyv updates" on top; the open chat with the brand; deal events inline (the brand's offer; "… is waiting for your draft: Don't post yet …" with Send your draft); the creator's own quick replies ("Sure, will do", "Can I have one more day?", "Sending the draft now", "Thank you!"). The "How you're told" box left the Inbox on both sides; those settings stay in Account.
- He asked: "give the link each time for me to review".

## HD-025: On a phone the brand gets five tabs at the bottom; Brand: Deals at 360 px

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: Deals · phone (360 px)" (node 335:1581).
- He chose the brand's phone tabs: **Home, Deals, Campaigns, Payments, Me**, matching the desktop sidebar; the Inbox stays on the bell at the top; Record moves into the Me menu. (Offered against Home, Deals, Campaigns, Inbox, Me.)
- He approved, as shown: a top bar with the logo, the bell and the brand's initials; the desktop page restacked to one column, each to-do's button full width under its words, the "everything else" rows as name, a short status with its date, fee; the tab bar with the current tab in Heritage pink.
- Changes his earlier "web only, no phone frames until I ask" (5 December 2026): he asked for phone views on 11 December 2026.

## HD-026: The Inbox on a phone: the chats, then one chat full screen

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: Inbox · phone (360 px)" (node 337:1589).
- He approved, as shown: screen one, the chats list (from the bell, which is highlighted; no tab marked current); screen two, a chat full screen without the tab bar: back arrow, the creator, the campaign and fee, a small Deal button; the same bubbles and events as desktop; quick replies in one row that scrolls sideways; the typing box, Send and the safety line.

## HD-027: A creator's page on a phone

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: A creator · phone (360 px)" (node 339:1611).
- He approved, as shown: one column: back link; the main card (initials, name, line, bio, the three trust badges stacked, the four facts in 2 × 2, Invite to a campaign full width with Save and ⋯ below); the Passport card large with its link; What brands say; Prices; the tab bar with Campaigns current.
- Also fixed on the way, on all six brand screens with the Passport card: its holder no longer clips the card's shadow (it showed as a pale band).

## HD-028: Find creators on a phone; phone versions for every screen; Figma first, then code

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: Find creators · phone (360 px)" (node 340:1625).
- He approved it, and said: "make for all the screens and let us start coding the screens, and make it working website and if we want to add any pages we will later add it on figma first and let us code the same... i gave all the screen ready to code in figma already".
- What it means: every screen gets its phone version in Figma; a new page is always designed in Figma first and coded after; he considers the Figma screens ready to code.
- Meets earlier rules: coding the screens now is outside the order of work (`CLAUDE.md` section 0b, D-212: new screens come in C-ii and C-iii, after step B) and building the look needs Adhi's recorded yes (section 0a rule 4). Starting the code therefore waits on a D-pending decision both founders approve; the phone versions in Figma go ahead under D-216.

## HD-029: On a phone, side panels become sheets from the bottom

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: sheets · phone (360 px)" (node 343:1672).
- He approved, as shown: the desktop side panels (invite to a campaign; a creator asked to change the offer) as sheets sliding up from the bottom over the dimmed page, with a grab handle, the close button, the same words, and every button full width (the quiet link centred under them).

## HD-030: The Me menu and Saved creators on a phone

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: Me menu, Saved creators · phone" (node 345:1722).
- He approved, as shown: the Me menu as a sheet from the bottom (opened from the initials at the top), now also holding Record (moved from the sidebar on phones, HD-025); Saved creators in one column with the list chips wrapping, each card's saved date, price, and delivery record on its own line; the Me tab current.

## HD-031: A new creator, an invitation sent, and nothing matching, on a phone

- Date: 2026-12-11
- Where: Figma, page "Colyv · Brands", screen "Brand: more states · phone" (node 348:1776).
- He approved, as shown: the phone versions of HD-020 (a creator with no record yet: "First deal / Ahead. No finished deals yet, which says nothing good or bad.", "Not yet" facts), HD-022 (the invitation banner with Undo; "Invited · waiting for …"; Withdraw invitation) and HD-021 (nothing matches, with the unread word and three full-width ways on).

## HD-032: Brand: Deals, four choices after the independent review

- Date: 2026-12-16
- Where: the coded Brand: Deals page (Figma frame 300:1095, phone 335:1581); asked in session after the independent review.
- He chose:
  1. **An offer written but never sent is a to-do**: "Finish and send your offer to @handle", button "Finish the offer". It no longer sits under "Nothing for you to do yet".
  2. **Late first**: anything already late comes first, then the most serious, then the soonest (the API's own order, as on Home).
  3. **"Open the payment"** on the payment to-do until the deal page is built, because "I've paid" would record nothing yet. It goes back to "I've paid" when the deal page really records it.
  4. **Brand: Payments is the next page.** Until then brands have no payment list on the website (the old Deals page's table is gone with HD-012); the pull request says so.
  5. **A draft or post under review says when it approves itself**: "Look today, then it approves itself", "Check by 18 Dec, then it approves itself" (ux.md: the approval window always visible; silence approves, trust-and-safety.md). Figma's verbs kept.
  6. **Two lines corrected**: the payment's context reads "pay by UPI or bank transfer" (nothing can be recorded here yet), and the empty page "When you write a creator an offer, the deal shows here."
  7. **Figma's brand laptop frames get the clean top bar** (role chip, Search, bell), matching the code ("Clean it", 16 December 2026).
- Also, as Figma has it: the kolam and "Made in Tamil Nadu" stay in the sidebar on every laptop; the sidebar scrolls on a short screen rather than hiding them. Every to-do button is 184 px so each label fits on one line (Figma updated to match).

## HD-033: Brand: Deals and the frame, brought up to the standards

- Date: 2026-12-24
- Where: the coded Brand: Deals page and the signed-in frame (pull request #180). Changed by Claude with Adhi; Erode Harish has not looked at the result yet.
- What changed:
  1. **The kolam leaves the sidebar**, the words "Made in Tamil Nadu" stay (D-243, both founders; Erode Harish's yes relayed). It replaces the last line of HD-032. Figma's laptop frames still show it and need the same change.
  2. **Show lists only the campaigns the brand has deals on, or an offer still to write for**, and appears once there are two or more. It filters by the campaign's ID (D-241), so two campaigns with one title stay apart, and choosing one is instant.
  3. **Payments has its page again**, at `/app/payments` for both roles, with the table the old Deals page had. It replaces HD-032 point 4's "until then brands have no payment list"; the designed Brand: Payments page is still to come.
  4. **When a refresh fails**, the deals already shown stay, under a line saying they may be out of date. A page opened inside the app with no connection says so instead of showing a skeleton for ever. (The website itself does not load with no connection yet.) Home, the creator's deals and Payments do the same.
  5. **No text size written for these screens is typed as a pixel value.** The shared button (15 px) and the initials circle (sized with its circle) still are, and are listed as such in `src/lib/standards.test.ts`; the Payments table and the small retry buttons use the framework's own sizes, not our tokens.
  6. **Words that were not always true are corrected**, after the independent review:
     - an accepted creator with no offer written yet is a to-do ("Write your offer to @handle"); before, the page could say nothing needed the brand;
     - finished work is "for you to check"; the draft is mentioned only when the deal agreed one, and the button is "See the work", since proof can be files with no post;
     - a payment to-do says when a dispute is open on the same deal, once the deals have loaded;
     - "Nothing for you to do yet" shows only when every deal below waits on the creator, on time and undisputed; late work says how late;
     - a campaign with nothing to do says so of that campaign only;
     - when the list of to-dos is cut short, it no longer says Home has them all, since Home is cut at the same place.
     - "needs you" is said of deals only, since applications and account matters are on Home; and never while a deal below waits on the brand (work that approved itself);
     - an offer whose date has passed says it can no longer be accepted, and that the creator can still ask for a new date;
     - with to-dos that did not load, the calm "No deals yet" page never shows; with deals that did not load, the to-dos still do;
     - an account with no profile yet is sent to set it up, instead of being told to try again; "Try again" says when it is trying, and nothing already shown goes away meanwhile.
  7. **Long lists say where they stop**: the newest 500 deals, the newest 100 payments.

Still to come: every to-do button opens "This screen is being built" until the deal page exists, so no to-do can be finished on the website yet. "Set up my profile" opens the same page until onboarding is built.
