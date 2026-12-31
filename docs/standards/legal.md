# Legal Standard

**For:** anyone building a feature, writing a word the product says, keeping a record about a person, adding an outside service or making a promise; read before building anything in the areas of section 3, and by the lawyer and chartered accountant answering section 4. **Checked against the code on 22 November 2026**, the whole file, at `c1a8774` (the app, `uv.lock`, `pyproject.toml`, the `Dockerfile`, the workflows and `infra/` are unchanged since `4a87b6c`, so the check stands for it too): every **Built** and **Owed** status, setting, clock, number, file path and test name that names the code was read against it, and the date of section 6's heading corrected. The earlier checks were on 19 November 2026 at `97d08e6` and, for section 3.15 and its gap row, on 20 November 2026 at `4a87b6c`: the licence check reads only the default environment, three dependency groups lie outside it, and the `ml` group, checked by hand on Linux, has five licences off the list. The law itself was not re-researched in that check: its rows keep the dates they were read (section 5). The bar is `CLAUDE.md` section 7.0: **no regulator's letter, court notice or user complaint should ever find us unprepared.**

**What this file is, and is not.** It is our map of the Indian law that touches a brand–creator marketplace, researched from public sources and dated (10 October 2026). It is **not legal advice**, and constraint 6 still holds: wherever a rule's exact reach, wording or number decides what we build, the row says **Confirm**, and a lawyer or chartered accountant answers it in the validation pack before launch. Nothing marked Confirm is built on a guess.

Status words in this file:

| Word | Meaning |
|---|---|
| **Built** | In the code or docs, with a test or a decision |
| **Owed** | We know what to do; it is not done yet. Tracked in `docs/BACKEND_COMPLETE.md` |
| **Confirm** | A professional must answer before we rely on it |
| **Founders** | Outside the code: the company, contracts, filings |

---

## 0. The practice we beat (Adhi, 6 November 2026: "sky high")

The law is section 3, and constraint 6 holds there: nothing in this table interprets it. These rows are the published practice of the platforms that will carry our app, and what we do beyond it. A row marked **(decision)** binds once a founder approves it.

| Benchmark | What the leader publishes | Our bar | Enforced by | Today |
|---|---|---|---|---|
| **Leaving is as easy as joining** (Apple; Google) | Apple: an app that supports account creation must let people start deleting their account inside the app, required since 30 June 2022 ([App Review, guideline 5.1.1(v)](https://developer.apple.com/help/app-review/guideline-reference/5-1-1-account-deletion)). Google Play: an in-app path **and** a web page that works without the app, declared in the Data safety form, required since 7 December 2023 ([Play Console help](https://support.google.com/googleplay/android-developer/answer/13327111)) | Deletion started in the app, on the website, and on a public page that needs no app and no install; a 30-day window to change one's mind; what is kept, and why, said before confirming | `tests/modules/me/` (deletion, D-122); the public page's test with the website | Backend **built** (D-122); the screens owed with the apps and the website |
| **What the store label says is what the code does** (Apple; Google) | App Store privacy details and Google Play's Data safety section, each a declaration the developer keeps true | Both labels **generated from the code's own registries** (`app/modules/me/account_deletion_registry.py`, and `NOT_EXPORTED` in `app/modules/me/export_service.py`), so a new table or field changes the label in the same change, never by hand (**approved, D-170**) | A test that fails when a registry entry has no label answer | The registries exist; the labels are not generated yet |
| **Privacy weighed before a feature is built, not after** (GDPR; the UK ICO; India's DPDP Act for its largest holders of data; added 11 November 2026) | GDPR Article 35: an assessment before processing "likely to result in a high risk", containing at least "a systematic description of the envisaged processing operations and the purposes", its necessity and proportionality, the risks to people, and "the measures envisaged to address the risks, including safeguards, security measures" ([Art. 35 GDPR](https://gdpr-info.eu/art-35-gdpr/), read 11 November 2026). The ICO screens each project against nine criteria (scoring, automated decisions, monitoring, sensitive data, large scale, combined datasets, vulnerable people, new technology, blocking a right or service): "In most cases, a combination of two of these factors indicates the need", and "if in any doubt, we would always recommend that you do a DPIA" ([ICO, "When do we need to do a DPIA?"](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/accountability-and-governance/data-protection-impact-assessments-dpias/when-do-we-need-to-do-a-dpia/), undated, under review; read 11 November 2026). In India the duty falls only on a **Significant Data Fiduciary**, one the government notifies on the volume and sensitivity of its data and the risk to people (DPDP Act section 10): a periodic assessment, an independent data auditor and a Data Protection Officer based in India; Rule 13 sets the assessment and an audit "once in every period of twelve months", a report of significant observations to the Board, and due diligence on algorithmic software, in force with Rules 5 to 16 eighteen months after 13 November 2025 ([section 10](https://www.dpdpa.com/dpdpa2023/chapter-2/section10.html) and [Rule 13](https://www.dpdpa.com/dpdparules/rule13.html), read from a site that reproduces the gazette text, 11 November 2026; the gazette itself not read) | A **privacy impact assessment in every proposal** for a feature that collects, shows, shares, keeps or sends out personal data, before the approval it asks for: Article 35(7)'s four parts; the ICO's nine criteria screened, each answered yes or no; and ours: what enters the export and the deletion registry, what the store labels say (D-170), any processor outside India. **Two or more criteria, or any ranking, matching or scoring of a person, means the full assessment**, read by both founders, its open questions added to section 4. We do this whether or not we are ever notified. **Unknown, and for the validation pack (constraint 6):** whether, or when, we could be notified as a Significant Data Fiduciary; what Rule 13's assessment and audit must contain and who may carry them out; whether an assessment done to this row's form would serve as one **(approved, D-188)** | A test over the proposals written after the decision that fails when one naming a table in the export or deletion registry has no assessment section **(approved, D-188)** | Each proposal's "Privacy & law" line (D-139) answers in one or two lines, not in Article 35(7)'s four parts; nothing screens against the nine criteria; our status under section 10 is unknown and not asked yet |
| **Persuasion audited, not assumed** (the law, and better) | The E-Commerce Rules' yearly dark-pattern self-audit, with the result displayed (section 3.4) | The audit **every quarter**, against the thirteen banned patterns, each screen and route named with its finding, the result published (**approved, D-170**) | The audit file, dated, in `docs/reports/` | The first audit owed before launch |

What moves a row from **(decision)** to binding: a founder's yes, recorded in `docs/DECISIONS.md` (`CLAUDE.md` section 5), with its enforcement built in the same change.

---

## 1. Rules for everyone building (binding)

1. **Every proposal has a "Legal" line.** It names which section of this file the feature touches, what we will do, and which Confirm items it waits on. No such line, no build. A feature whose Confirm item decides its design waits; one where it only decides wording ships behind a setting that stays off (the pattern of D-070 and D-085).
2. **Persuade, never trick** (section 3.5). The thirteen dark patterns the Central Consumer Protection Authority bans are banned here, in the API's design as much as on any screen.
3. **Say only what is true and checkable.** No "guaranteed", "verified", "certified", "safe" or "instant" unless a defined check makes it so, and the check is named. The money words of constraint 1 stay banned (`tests/test_banned_terms.py`).
4. **Anything we show about a person or business is a fact from the record**: dated, with its sample size, and with the other side's answer where one exists (section 3.12). Never an adjective.
5. **Consent is an event**, stored with the time and the notice version it answered, and withdrawing it is as easy as giving it: every consent has its own withdraw endpoint (`security.md` section 7).
6. **Only what a feature needs**, kept only as long as it needs it, in the person's export or explained in `NOT_EXPORTED`.
7. **We never hold, move or route money** (constraint 1). A design that would put us in the flow of funds stops here; payment-aggregator regulation (section 3.9) is the reason, not only our principle.
8. **Each law has an owner and a date.** This file is re-checked once a quarter and whenever a new rule is notified. Each row's sources carry the date they were read.

---

## 2. The company itself (founders, before the first real user)

| Item | Why it matters | Status |
|---|---|---|
| **Incorporate** (private limited company or LLP), with a registered office | Terms, privacy notice, grievance officer, GST and every contract need a legal person to name. A sole founder's name on them makes the founder personally liable | Founders |
| **Founders' agreement** with vesting, and every founder and contributor **assigning their code, designs and name rights to the company** | Most early-stage lawsuits are between founders, or over who owns the code. Every investor's lawyer asks for this first | Founders |
| **Trademark search, then filing** for the product's name in classes 9, 35 and 42 | Launching under a name someone else registered invites a cease-and-desist and a forced rename. The name (Colyv) is itself still awaiting both founders' agreement | Founders |
| **Startup India (DPIIT) recognition** | Tax and compliance relief, and cheaper trademark filing for startups | Founders |
| A separate company bank account | We never hold users' money, but the company's own income must never mix with a founder's | Founders |

---

## 3. The law, area by area

### 3.1 Personal data: the Digital Personal Data Protection Act, 2023, and the DPDP Rules, 2025

**When.** Rules notified 13–14 November 2025, in three phases: the Data Protection Board at once; consent managers (Rule 4) after 12 months, **13–14 November 2026**; **every core duty of a business** (notice, consent, security, breach notice, retention, erasure, children, grievances: Rules 3, 5–16, 22–23) after 18 months, **13–14 May 2027**. Penalties reach ₹250 crore per breach of duty.

| Duty | What we do | Status |
|---|---|---|
| Search engines showing a published Passport (item 85, D-121) | The sitemap feed and the Passport's structured data are built and stay off (`PASSPORT_INDEXING`) until the publish notice says the Passport may appear in search engines and AI search. Unpublishing removes it from the feed at once; search engines drop it on their next visit | Built (off); **Confirm** (the notice's wording) |
| Notice before consent, in plain English, listing the data, the purpose and how to withdraw (Rule 3) | Every consent records the notice version it answered (D-036, D-055, D-085). The wording itself comes from the validation pack | Built (mechanism); **Confirm** (wording) |
| Consent free, specific, withdrawable as easily as given | A withdraw endpoint for every consent. A new UPI ID waiting its 24 hours (D-107) carries its own consent and is withdrawn with the ID, or cancelled alone, never needing a code | Built for the Passport, rate card and UPI ID; **Confirm** the UPI notice says a new ID waits 24 hours |
| Reasonable security safeguards (Rule 6) | `security.md`, ASVS level 2 | Owed: the items `security.md` lists |
| Breach: tell the Data Protection Board and every affected person (Rule 7) | `docs/INCIDENT_RESPONSE.md` section 5. Sources describe a detailed report to the Board within 72 hours; the exact clock is a Confirm item | **Confirm** |
| Erase when the purpose is served or consent is withdrawn; publish retention periods (Rule 8) | **Account deletion is built** (item 6, D-122): asked in the app with a code, refused while a deal is unfinished, done 30 days later unless cancelled; what no law asks us to keep is erased, and what one may (deal records, payment records, disputes, proof files, reports, takedowns, the admin log) is kept under a `RETENTION_<KIND>_DAYS` setting left unset, never a guessed period, and listed to the person before they ask. The other side keeps each deal's facts with "a creator (or brand) who left" (section 3.12). Images shown with drafts (item 27, D-144) are kept with their draft, as the draft's text is, on the proof files' setting (Adhi's choice, 29 October 2026). **Confirm:** each period; that unpublished draft images, creative work never posted, may be kept on the same basis as proof of posted work; that the de-identified deal facts may stay visible to the other side; that a departed creator's city may stay on them; the notices' wording. A data export's file is kept only until it is downloaded, at most 24 hours (D-111). A new phone number waiting to replace the old (D-108) is deleted once the change is made or cancelled, and no earlier number is kept | Built (mechanism); **Confirm** (periods, the kept facts) |
| **Children (under 18): verifiable parental consent; no tracking, behavioural monitoring or targeted advertising** (Section 9, Rule 10) | Adults only (D-086, section 3.10) | Built; **Confirm** |
| Sessions (item 81, D-114): what each app said it is at sign-in | Only a platform and a label the app sends, to tell sessions apart; in the export with its purpose. **No address or location** is kept. Retention of ended sessions waits on the validation pack, like the rest of the session table; **whatever it says, an account's earliest session stays while the account does**, or the check for its first login is replaced first, since a UPI ID and a first passkey rest on it (D-246) | Built; **Confirm** that this security purpose needs no consent of its own |
| A brand's saved creator lists (item 66, D-129) | Private to the brand: the creator is never told, and a list shows a creator only while the brand could find them in search. The lists are in the brand's export; a creator who deletes their account leaves every list. The creator's own export does not say which brands listed them. **Confirm** whether a creator's right to a summary of their data (section 11) reaches being on a brand's list, and if it does, whether naming the brand is required | Built; **Confirm** |
| Connected Instagram and YouTube accounts (item 29, D-134) | Connecting is a consent event: the notice version is kept on each connection, and disconnecting deletes it at once, as easily as it was given. We read only the handle and the follower or subscriber count, and keep the latest only; signed-in brands see the count beside the creator's own, and the public Passport shows only that the creator controls the account, never a count (D-135, keeping D-042); the platforms' tokens are sealed and never exported. The export holds the connection; deleting the account erases it; Meta's deletion callback is honoured with a status page. **Confirm:** the notice's wording; Google's API User Data Policy (Limited Use) and Meta's Platform Terms; processing by Meta and Google outside India | Built (off); **Confirm** |
| No biometric data held (passkeys, D-113) | A fingerprint or face only unlocks the key on the person's own phone and never reaches us; we keep each key's public half, its authenticator's make and a name | Built |
| Limited sign-ins and recovery codes (D-258) | A record of each limited login, who was told, and when recovery codes were made and used. In the person's download, and deleted with the account. **Confirm** how long to keep them | Built |
| A brand's team (item 13, D-148) | An invited number is kept only as a keyed hash, until the invite ends, and nothing is sent to it: the person was never asked. A member's first name, roles and memberships are in their export, with their purpose, and erased with their account; their first name is shown to creators beside the brand's on what they did, read from their membership each time, never copied into the creator's notices, so erasing their account erases it there too. Handing a brand over moves the business's profile, campaigns and deals to the new owner, and each creator with a deal still open is told, with the new owner's first name, read live like the rest (D-151); the former owner's own notices, sessions and keys stay theirs; the brand's takedowns move to the new owner, and the admin log keeps who was told before. **Confirm:** that showing a member's first name to creators needs no consent beyond the member's joining; that handing a business's profile and deal history to another person needs nothing more than the owner's act | Built; **Confirm** |
| The free quarterly city rate report (item 84, D-200) | Aggregates only: asking prices from published rate cards, each creator counted once, null below 5 creators, every figure rounded to the nearest ₹100, no creator's or brand's id, handle or name in it; stored as a snapshot no one can change once published, in nobody's export (`NOT_EXPORTED`: the report says nothing about any creator or brand; its row keeps the account id of the admin who published it, kept for ever with the published report). Agreed fees, from accepted memos, are built and **switched off** (`RATE_REPORT_AGREED_FEES`) until the lawyer answers and a founder amends D-078. The method is public (`docs/RATE_REPORT_METHOD.md`). **Confirm:** that an aggregate held to these floors is not personal data; whether counting agreed fees, even anonymously, needs a notice, consent or a memo term; whether a creator who later unpublishes or deletes leaves a past quarter's figures | Built (agreed fees off); **Confirm** |
| A contact for privacy questions and grievances, published (Rule 14) | The grievance officer of section 3.3 can serve both | Owed (founders name the person) |
| A brand's words drafted into a campaign brief (item 40, D-156) | A brand's own description of what it wants, sent to Anthropic to draft a brief; kept a week with the draft, in the asker's export, erased with the brand or unlinked from a member who leaves. Nothing about a creator is sent. **Built, switched off** until the validation pack confirms the processor outside India (below) and the notice beside the box | Built (off); **Confirm** |
| **A direct offer's brand, before it is a user** (D-189) | A creator gives us a brand's name and WhatsApp number, so the brand never chose to give them to us: the privacy impact assessment in D-189 (one ICO criterion, so the short form). Kept only for the purpose, delivering one offer: the number in clear and the name only while the offer waits, then erased in the same statement that ends it; a keyed hash of the number counts the weekly limits and holds "stop these", which ends every offer from that creator still waiting at that number, each stopped row keeping exactly its id, its creator, the number's keyed hash, the link's keyed hash, its status, its times (made, changed, due to expire, ended) and its currency, every term and the first opening erased (D-207); a number's codes are deleted once older than 24 hours, by the first hourly run that completes after that (up to 1,000 a run, oldest first), whether or not an offer to it still waits: its login codes unless an account holds the number (D-207, "purge after 24 h", and its addendum of 3 December 2026), a direct offer's codes whoever holds it (D-235); the record of each code asked at a link (`direct_offer_code`, D-235: the offer and the time only, never the code, the number or who asked) is deleted once older than 24 hours and its offer no longer waits, and with its creator's account, and is named, not exported, in the export (the short privacy assessment in D-235); an offer that ended without a deal is deleted 30 days after it ended, by an hourly job, and a stopped one when its creator's account is deleted; a creator's offers are in their export (never the number) and erased with their account unless they became a deal. Nothing is sent to the number unless its holder asks for the code, and nothing at all to a number whose account and the creator have blocked each other, which also cannot accept (D-207). The brand gives its own email and date of birth (only the confirmation's time kept, D-086) when it accepts. **Built, switched off** until both notices and the code's own sender exist: the link page's, in the code (a placeholder until then), and the code's message, as its own WhatsApp template registered with MSG91 and named in `MSG91_DIRECT_OFFER_TEMPLATE`, sent from a WhatsApp number of its own named in `MSG91_DIRECT_OFFER_WHATSAPP_NUMBER` (D-235); the code never goes out on the login template or the login's number. `DIRECT_OFFERS_ENABLED` alone turns nothing on, and the app refuses to start with it on while any of the three is missing. **Confirm:** that wording; that the creator may give us a business's number for this purpose; that a "stopped" number's keyed hash may be kept until the creator's account is deleted (Adhi approved keeping it so, 18 November 2026; the period itself is the validation pack's); that the brand's account made at the link needs no consent beyond accepting | Built (off); **Confirm** |
| Processors on contract: AWS, Sentry, MSG91, Anthropic | Data processing terms with each, kept with the validation pack | Founders |
| Data leaving India | Allowed unless the government restricts a country; Sentry and Anthropic process outside India | **Confirm** |

### 3.2 Security incidents: CERT-In Directions of 28 April 2022 (in force 28 June 2022)

They apply to **every body corporate**, not only large ones.

| Duty | What we do | Status |
|---|---|---|
| **Report listed cyber incidents to CERT-In within 6 hours of noticing them** | `docs/INCIDENT_RESPONSE.md` section 5 | Built (10 October 2026) |
| **Keep the logs of all ICT systems for 180 days, within India** | CloudWatch in Mumbai, kept 180 days, and OpenTofu refuses less (`log_retention_days`, D-086) | Built |
| Synchronise clocks with NIC or NPL time, or a source that does not deviate from them | ECS and RDS use the Amazon Time Sync Service | **Confirm** that it satisfies the direction |
| Name a point of contact with CERT-In | A founder | Founders |

### 3.3 Hosting what users post: the IT Act, 2000, section 79, and the Intermediary Rules, 2021 (amended 10 February 2026)

We host pitches, briefs, notes, proof links and screenshots. Protection from liability for them (safe harbour) holds only while we do our due diligence.

| Duty | What we do | Status |
|---|---|---|
| Publish terms of use, a privacy policy and the rules users must follow | Drafted by a lawyer; served by the frontend | **Founders** + **Confirm** |
| A grievance officer, named and published | Founders name the person; the same officer serves DPDP Rule 14 (section 3.1) | Founders |
| **Acknowledge every complaint within 24 hours; resolve within 7 days** (cut from 15 by the 2026 amendment); **prohibited content (rule 3(1)(b)) within 36 hours** (cut from 72); **content that exposes, shows sexually, or impersonates the person complaining (rule 3(2)(b)) within 2 hours** (cut from 24). Impersonation was missing from this row until 15 October 2026 | Reports (D-061) carry these clocks (item 51, D-103): acknowledged at filing with the time they will be answered by; `impersonation` and `intimate_content` 2 hours; `abuse`, `fake_profile`, `spam` and `other` 36 hours; `non_payment` 7 days; the queue nearest deadline first; admins warned 30 minutes before and when one passes (`app/modules/admin/report_clocks.py`). **Confirm** which category falls under which clock: where one could fall under two, it takes the shorter | Built (mechanism); **Confirm** (mapping) |
| **Remove content within 3 hours of a court order or government notice** (cut from 36 by the 2026 amendment, rule 3(1)(d)); since 15 November 2025 a notice comes from an officer of Joint Secretary or DIG rank or above, names the law and the item. **Keep removed content and its records 180 days** (rule 3(1)(g)) | An admin withholds one creator profile, brand or campaign (item 52, D-104): everyone else gets 451 and it leaves every list; the owner keeps the account and is told; deals carry on. Each takedown records the order, when it reached us and the 3-hour deadline it was measured against (`late`), and preserves the item's text as it stood; the app's database login cannot delete one. **Confirm** that withholding text this way is "disabling access", that the preserved copy meets rule 3(1)(g), how long it is kept after 180 days, and whether to register on the Sahyog portal. **Founders:** who watches for orders, at night too, since the clock starts when one arrives | Built (mechanism); **Confirm**; Founders |
| Label synthetically generated **audio, image or video** | Our AI produces text only (proof reading, D-070), which the definition excludes. If we ever generate images or video, labels and metadata come first | Not applicable today |

### 3.4 Selling services online: the Consumer Protection Act, 2019, and the E-Commerce Rules, 2020

A platform where brands find and book creators' services is very likely a **marketplace e-commerce entity** (**Confirm**). As reported, the Amendment Rules, 2026 were notified 9 September 2026 and take effect **1 January 2027** (**Confirm** the text).

| Duty | What we do | Status |
|---|---|---|
| Show the company's name, address and contact details, and a customer-care contact | Frontend, once incorporated | Founders |
| Grievance officer: **acknowledge within 48 hours, resolve within one month**, give the complainant a copy | Shared with section 3.3, and the stricter clock wins | Owed |
| **Explain publicly the main parameters that rank sellers and services, in descending order of importance** (Rules 5(3)(d) and, from 2027, 5(3)(f)) | Creator search, a campaign's matches, campaigns-for-me and "like my best" (D-133: closeness of public profiles to creators who finished a deal with the brand) all rank people. A public page must say, in plain words, what moves someone up (for example: free on the date asked, niche, city, delivery record), in order. It changes in the same pull request as the ranking code | **Text written** for a campaign's matches and campaigns-for-me (`docs/RANKING_EXPLAINED.md`, D-167); the page owed with the website, and the other lists' sections as each next changes |
| **Sponsored listings labelled clearly** | We sell no placement today. If we ever do, it is labelled in the API (a field), not only on screen | Rule for the future |
| **Yearly dark-pattern self-audit, with the result displayed** | Section 3.5; the first audit before launch | Owed |
| Do not use what the marketplace learns to promote ourselves or one seller over others without consent | Matching ranks on the brief and the record, never on who pays us | Built (D-052), kept |
| No unfair trade practice; no misleading advertisement (sections 2(47) and 2(28)) | Rule 3 of section 1 | Ongoing |

### 3.5 Persuasion, not manipulation: the Guidelines for Prevention and Regulation of Dark Patterns, 2023

Notified 30 November 2023. The Consumer Protection Authority's advisory of June 2025 asked platforms to self-audit within three months, and from 2027 the E-Commerce Rules make the audit yearly.

**Honest persuasion is legal, and we use it.** Showing a real fact at the moment it helps, a default that serves the user, a true count of how many others did something, a reminder before a real deadline. **Deception is not, and we never use it,** however well it converts. The thirteen banned patterns, and our rule for each:

| Banned pattern | Our rule |
|---|---|
| False urgency | A deadline or a "spots left" count only when it is real and comes from the record (a campaign's closing date, its invitation limit) |
| Basket sneaking | Nothing is ever added to what someone buys or agrees to without their own action |
| Confirm shaming | Declining, withdrawing and opting out are worded as neutrally as accepting |
| Forced action | No feature requires an unrelated action (sharing contacts, publishing a Passport) to use another |
| Subscription trap | When we charge, cancelling is one action, as easy as subscribing, and no card is taken for a "free" trial |
| Interface interference | The choice that is better for us is never styled to look like the only choice |
| Bait and switch | The terms shown are the terms applied; a memo once accepted does not change, and the deal record proves it (D-057). A figure agreed through a counter-offer is shown beside a different memo fee, so the creator sees any change before accepting (D-123) |
| Drip pricing | Every charge is shown before commitment, in full, never revealed at the last step |
| Disguised advertisement | Anything paid for is labelled; creators' content carries its ad disclosure (section 3.7) |
| **Nagging** | Notifications obey each person's preferences and quiet hours (D-079). A reminder repeats only on a real change or a real deadline. A campaign alert (D-130) comes only from an alert the creator saved, once per campaign, at most 20 a day, and is muted in one tap |
| Trick question | Consent and settings questions are worded so that "yes" means yes |
| SaaS billing | No silent renewals or charges after a free period without a clear, timely notice |
| Rogue malware | Never: no hidden code, no misleading download |

Every screen design is checked against this table (`ux.md`), and `docs/PSYCHOLOGY_AND_TRUST.md` uses only the left side's allowed versions.

#### The growth levers we use, hard and on purpose (Adhi, 10 October 2026: "we need to, to survive, in legal ways")

Persuasion is not the enemy; deception is. Every lever below is legal **because the fact behind it is true**, and each one works harder for being true: a marketplace lives on trust, and one fake "3 spots left" found out costs more users than it ever won. The column on the right is the line; crossing it turns the lever into a banned pattern.

| Lever | How we use it | The line |
|---|---|---|
| **Social proof** | "14 food creators in Coimbatore applied this week", "Brands paid on time in 92% of 38 deals" | Real counts from the record, with the sample size; never invented, rounded up or borrowed from elsewhere |
| **Scarcity** | A campaign's real closing date; "25 invitations, 3 left"; "booked until 20 Nov" | Only limits that exist in the product; never a timer that resets |
| **Urgency** | Reminders before a real deadline: memo answer, proof review, payment due | Only real deadlines, and within each person's notification settings (D-079); never nagging |
| **Loss aversion** | "Your 4 finished deals are not on your Passport yet", "This payment becomes late tomorrow" | True statements about their own account; never guilt or shame ("No thanks, I don't want more deals" is confirm-shaming) |
| **Reciprocity** | Free tools that help before we ask for anything: fair-rate guidance, the media kit, the deal record | Free means free; any later charge is shown before commitment, in full |
| **Commitment, one step at a time** | Profile, then Passport, then first application; progress shown truthfully | Every step can be undone; no step is forced to use another feature |
| **Endowment** | A creator's record and Passport grow in value the more they deliver, a reason to stay that they earned | Their data stays theirs: the export is always one call (DPDP), so the switching cost is value, never lock-in |
| **Defaults that serve the person** | A repeat deal arrives pre-filled; reminders start on, and turn off in one tap | A default never spends their money, publishes them, or shares their data |
| **Anchoring** | Fair-rate guidance shows the real range for their niche and city before they quote (D-056) | Real market data with its sample size; null below the floor |
| **Status** | Badges for verifiable facts only: "10 deals delivered on time" | Never bought, never given by us by hand, never for anything unchecked |
| **Referrals** | Invite codes credit who brought whom (D-080) | Any reward is disclosed in full, with its abuse limits designed first (`trust-and-safety.md`) |
| **Speed** | One tap to repeat, accept, decline or pay | The same one tap to cancel, withdraw or leave |

### 3.6 Reviews and ratings: IS 19000:2022

The Bureau of Indian Standards' standard for online consumer reviews has applied since 25 November 2022. It is described as **voluntary** as of July 2025, and the government has consulted on making it mandatory. We meet it anyway: our ratings and records come only from real deals between the two parties; they are never bought, never written by us, never hidden for being negative; each shows its date and how many deals it rests on (D-038). Feedback after a finished deal (item 77, D-136) follows the same rules: three fixed scores and a note from each side, sealed, hidden until both answered or 14 days passed, shown beside the other side's own words and beside the hard records, null below three. **Confirm** whether we may, or must, remove a note, and on what grounds (it is the writer's statement, shown as theirs: section 3.12).

### 3.7 Advertising by creators: ASCI and the Consumer Protection Authority

| Rule | What it means for us | Status |
|---|---|---|
| ASCI Influencer Advertising Guidelines (in force 14 June 2021, updated since): a clear label (#ad, #sponsored, the platform's paid-partnership label) in the first lines or seconds. **Addendum of 7 April 2025:** finance and health creators disclose their qualifications. Virtual influencers say they are not human | The memo carries `disclosure_required`; the creator confirms disclosure when submitting proof. The content pre-check (item 39) flags, never decides | Built (confirmation); Owed (item 39) |
| The Consumer Protection Authority's Endorsement guidelines (January 2023); under the Act, **a creator who endorses misleadingly can be fined up to ₹10 lakh, ₹50 lakh for a repeat, and barred from endorsing** | We tell creators this plainly, and we never pressure anyone to drop a disclosure | Owed (copy, from the validation pack) |
| Brand and creator are both responsible for the disclosure | We are neither, but our records show who agreed to what | Built (deal record) |
| Our own marketing must be truthful and substantiated (ASCI code) | Rule 3 of section 1 | Ongoing |

### 3.8 Tax

**The Income-tax Act, 2025 replaced the 1961 Act on 1 April 2026.** Old section numbers survive in common use, but the law now cites the table in section 393.

| Rule | Why it touches us | Status |
|---|---|---|
| **TDS by an e-commerce operator** (old section 194O, now section 393(1), table item 8(v)): 0.1% on the gross amount of services facilitated through the platform, **even where the buyer pays the seller directly**, which the law deems paid by the operator | Brands pay creators directly through us as a facilitator. Whether we count as an "e-commerce operator" for these deals, from what threshold, and how a platform that never holds the money can deduct, decides our whole payment design | **Confirm, before launch, first priority** |
| **TDS on benefits** (old 194R, now 393(1) item 8(iv)): 10% when barter goods kept by a creator exceed ₹20,000 in a year from one giver (CBDT Circular 12 of 2022: not due if the product is returned) | This is the brand's duty, not ours. Item 33 tracks the running total so neither side is surprised | **Confirm** (wording), then Owed (item 33) |
| GST TCS by an e-commerce operator (CGST Act section 52) | Due only where the operator collects the consideration. We never do, so it appears not to apply | **Confirm** |
| Our own GST on what we charge, once turnover crosses the threshold | Founders, with a CA | Founders |
| Invoices and yearly statements for users (E6) | Waits on the GST and TDS answers | **Confirm** |

### 3.9 Payments: RBI and NPCI

| Rule | What it means for us | Status |
|---|---|---|
| The RBI's payment aggregator rules regulate anyone who receives and settles money for merchants | We receive and settle nothing (constraint 1), so they do not reach us. The UPI pay link (D-085) only opens the brand's own UPI app with the creator's ID filled in | Built, kept |
| NPCI's September 2026 privacy direction: mask phone-number UPI IDs, and offer chosen names | We refuse any UPI ID with a phone number in it, and say how to make one with a name (D-085, D-256) | Built |
| UPI person-to-person limit: ₹1 lakh in 24 hours from one bank account | No pay link above it; the brand pays by bank transfer (D-085) | Built |

### 3.10 Contracts, and who can make them

| Rule | What it means for us | Status |
|---|---|---|
| Indian Contract Act, 1872, with the IT Act section 10A: a contract made electronically is valid | The deal memo is the brand's and creator's contract, and we are not a party to it. The terms of use are ours with each user. A lawyer drafts both | **Confirm** |
| **Who binds a business** (item 13, D-148) | A brand's owner chooses each team member's role, and a member's act within it (sending a memo, approving proof, marking paid) is the brand's: the record seals which person acted. Handing the brand over makes the new owner the business's account holder for the deals already agreed. We are a party to neither | **Confirm**: that a member's act binds the business, given the owner chose the role; that a hand-over carries the agreed deals with it |
| **A minor cannot contract** (section 11; a contract with a minor is void, and a guardian cannot sign a service contract on a minor's behalf: *Raj Rani v. Prem Adib*, Bombay High Court) | **Adults only (D-086).** Creating a profile takes a date of birth, checked against today in Tamil Nadu; only the time of the confirmation is kept, never the date. Nothing is built for minors | Built; **Confirm** that this is enough |
| Stamp duty on agreements (Indian Stamp Act and Tamil Nadu's rates) | Whether an accepted memo is an "agreement" that needs stamping | **Confirm** |
| Disputes: governing law, courts (Coimbatore), and arbitration in the terms of use | We record, we never adjudicate (disputes, D-028, D-035) | **Confirm** |

### 3.11 Content and intellectual property

| Rule | What it means for us | Status |
|---|---|---|
| Copyright Act, 1957, sections 19 and 30: a licence must be in writing, signed by the owner; with no stated duration it is **deemed five years**, and with no stated territory, **India** | Our memo states usage rights in days, explicitly. **Whether a click-accepted memo counts as "signed"**, or needs an electronic signature (item 35, eSign), is the question | **Confirm** |
| The creator owns their content; a brand gets only what the memo licenses | Never described as a transfer of ownership | Built (memo wording) |
| From which day a memo's usage days run (item 70, D-132) | The brand's content library counts them from the Tamil Nadu day the work was approved, and says so beside every date; it states the memo's terms, never a right. **Confirm** the day the memo's wording should name (approval, posting, or the memo's acceptance), and change the count with it | Built; **Confirm** |
| Trademarks and logos a brand uploads are theirs to use | The terms of use say so | **Confirm** |

### 3.12 What we say about people and businesses: defamation

Criminal defamation is now section 356 of the Bharatiya Nyaya Sanhita, 2023, in force since 1 July 2024; civil claims run alongside. A public record that a brand paid late is lawful when it is **true and in the public good**, so it must be both, every time:

- only facts the record holds, with dates (`unpaid` is "not marked paid by day N", never "a defaulter");
- the sample size beside every figure, and `null` below the floor (D-038);
- the other side's account beside a dispute (D-028, D-035), and "unresolved is a fact about the dispute, not a finding about either of you";
- a payment the brand marked sent and the creator says has not arrived (D-249) is shown as what each side says: "marked paid; creator says not received", never "did not pay". **Confirm** the wording, and that a count of these beside a business's record is fine;
- a payment the creator says came to less than agreed (D-257) is shown as what each side says, with how many such payments there are. It marks nobody: tax held back or a bank's charge also makes less arrive. **Confirm** the wording, how tax held back from a payment should read, and whether the count may ever lower a brand's record;
- no adjectives about a person, ever.
- a look-alike name (item 75, D-118, D-248) is shown as two facts: which brand's name it reads as, and that this account has not verified that brand's domain; never "fake". **Confirm** whether naming other companies' brands in the curated list needs anything, and the wording of the publishing hold;
- a brand's verified domain (item 74, D-106) is shown as what was checked: the domain, since when, and when the registry says it was registered; never "verified brand". It changes no ranking (section 3.4). **Confirm** whether showing a business's registration date needs wording.

### 3.13 Login codes and messages: TRAI

| Rule | What it means for us | Status |
|---|---|---|
| TRAI's commercial-messaging regulations (TCCCPR 2018): every SMS from a business goes from a registered sender, with a template registered on DLT; variable tags required on new templates from 14 January 2026 | Login codes go by WhatsApp first (MSG91, D-058). **Any SMS fallback needs DLT registration first** | Founders (DLT), with MSG91 |
| WhatsApp's business policy: people opt in to business messages | Login codes, the codes asked for before a risky change (D-107), and the code to a new number before it replaces the old (D-108), are requested by the person, through the same authentication template; anything else waits for E1 and its opt-in | Owed with E1 |
| Alerts in a browser (D-254) | Sent only where the person turned them on, in that browser's own question; turned off in one tap, even while the feature is off, and at logout. Each kind that is not urgent can be muted (D-079); alerts about a deadline, a payment or the account's safety cannot, short of turning alerts off. We keep the address and keys the browser gave us, erased with the account and dated in the export. The words are encrypted for that browser, so Google, Mozilla, Apple and Microsoft, who carry them, see only that we sent a message to that browser, its size, whether it is urgent, how long to keep it, and a code that is the same for messages about the same deal and means nothing else to them. **Confirm** the notice's wording, and that these four, outside India, are named in it | Built (off) |

### 3.14 Accessibility

The Rights of Persons with Disabilities Act, 2016 requires accessible information and communication technology. We hold the frontend to WCAG 2.2 AA (`frontend.md`). **Confirm** which standard binds a private platform.

### 3.15 Open-source licences

Unicode's confusables data (`app/core/unicode_data/`, D-118) is vendored under the Unicode License v3, a permissive licence whose notice is kept beside the file, as it requires. Every dependency's licence is known before it is added (`security.md`); a copyleft licence (GPL, AGPL) in the served app needs a decision. Syft's SBOM lists every licence in the API image on each CI run, and **CI fails on any Python dependency whose licence is not on the approved list** (D-086): permissive licences, plus LGPL-3.0 and MPL-2.0 for libraries used unchanged. It checks only the environment `uv sync --locked` makes in CI (`pip-licenses` over `.venv`, `.github/workflows/ci.yml` line 319): the app and the `dev` group, uv's default. **Not checked:** three of the four dependency groups in `pyproject.toml`: `ml`, which the embeddings image installs (torch, sentence-transformers and what they bring); `load` (Locust, the load test); and `mutation` (mutmut, the nightly mutation run); `load` and `mutation` run only on our machines and in CI, never in an image. Nor the images' system packages in Syft's SBOM, nor the frontend's packages (`frontend/pnpm-lock.yaml`, `frontend/apps/mobile/pubspec.lock`). And `pip-licenses` leaves out pip, setuptools and wheel unless asked (`--with-system`), so the check never reads them. **Run by hand on 20 November 2026 over the `ml` group on Linux**, as the embeddings image installs it: `uv sync --locked --no-dev --group ml --no-install-project` (the `Dockerfile`'s command) in a `python:3.14-slim-trixie` container, then `pip-licenses` 5.5.5 with `--from=mixed`. The lock names 107 packages for that command; 104 were installed, the other three being for another platform only (`colorama` and `tzdata` on Windows, `httpx2-jsfetch` in the browser); `pip-licenses` read 103 of the 104, every one but setuptools, read separately with `--with-system` (84.1.0, MIT). The same allow-list failed (it stops at the first, numpy); read against the full listing, five packages declare a licence string not on it: numpy (BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0), regex (Apache-2.0 AND CNRI-Python), torch (Apache-2.0, with the LLVM exception, and BSD, BSL-1.0, ISC, MIT, Zlib), tqdm (MPL-2.0 AND MIT) and transformers ("Apache 2.0 License"). None names GPL or AGPL; whether each is accepted is a founder's decision (section 6).

### 3.16 Our own AI features

| Rule | What it means for us | Status |
|---|---|---|
| The AI provider processes personal data for us (DPDP) | Proof reading is off until the validation pack answers (D-070) | Built (off) |
| A decision with real effect on a person is never taken by the AI alone | AI flags and suggests (proof reading, item 39 pre-check, item 40 briefs); a person decides | Rule |
| The 2026 rules on synthetic media | Text only today; see section 3.3 | Not applicable today |

### 3.17 Creators are independent

Creators are independent professionals contracting with brands, never anyone's employees, and never ours. We do not set their hours, supervise their work or pay them; nothing in the product or its words suggests otherwise.

---

## 4. Questions for the validation pack (lawyer and CA), by priority

**Before any code depends on them:**

1. **Income-tax Act 2025 section 393(1) item 8(v) (old 194O):** are we an e-commerce operator for deals brands pay directly, and if so, how does a platform that never holds the money comply?
2. **Under-18 creators:** confirm that adults-only, with a declared date of birth, satisfies DPDP section 9 and contract law, or say what does.
3. **Are we a marketplace e-commerce entity** for services under the E-Commerce Rules, and which of the 2026 amendments apply from 1 January 2027?
4. **Click-accepted usage rights:** do they satisfy Copyright Act section 30, or must the memo be e-signed?

**Before launch:**

5. DPDP: the notice wording for each consent; retention periods; the breach clock; cross-border processors.
6. CERT-In: does the Amazon Time Sync Service meet the clock-synchronisation direction?
7. Stamp duty on an accepted memo, in Tamil Nadu.
8. GST TCS (section 52) not applying, confirmed in writing.
9. TDS on benefits (old 194R): the wording we show brands and creators.
10. Terms of use, privacy policy, grievance process, and governing law and arbitration.
11. The accessibility standard that binds a private platform.
12. Team seats (item 13): that a member's act within the role the owner gave binds the business; that showing a member's first name to creators needs no further consent; that handing a brand to another person carries its agreed deals and history with no further step.
13. Direct offers (D-189, D-207): the notice on the link page, and the wording of the code's own WhatsApp template (the feature stays off without both); that a creator may give us a business's name and WhatsApp number to deliver one offer; how long a stopped number's keyed hash may be kept; that accepting at the link is enough to make the brand's account. Still open: D-207 corrected what is kept, not how long, and answers none of these.

---

## 5. Sources (read 10 October 2026)

- Section 0's privacy impact row (read 11 November 2026): [GDPR Article 35](https://gdpr-info.eu/art-35-gdpr/); [ICO, "When do we need to do a DPIA?"](https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/accountability-and-governance/data-protection-impact-assessments-dpias/when-do-we-need-to-do-a-dpia/); [DPDP Act section 10](https://www.dpdpa.com/dpdpa2023/chapter-2/section10.html) and [DPDP Rules, Rule 13](https://www.dpdpa.com/dpdparules/rule13.html), as reproduced by a third-party site (MeitY's own page refused automated reads that day), to be checked against the gazette by the validation pack
- DPDP Rules phases and duties: [Wikipedia, DPDP Rules 2025](https://en.wikipedia.org/wiki/Digital_Personal_Data_Protection_Rules,_2025); [DPDP Rules, all 22 rules with effective dates](https://dpdpa.dcomply.in/rules/); [EY: DPDP Act and Rules](https://www.ey.com/en_in/insights/cybersecurity/transforming-data-privacy-digital-personal-data-protection-rules-2025)
- CERT-In Directions 2022: [DataGuidance](https://www.dataguidance.com/news/india-cert-issues-cybersecurity-direction-mandating); [Siri Law: the 6-hour mandate](https://sirilawllp.com/a-comprehensive-guide-to-indias-cert-in-6-hour-cyber-incident-reporting-mandate/)
- IT Rules amendment 2026: [Khaitan & Co](https://www.khaitanco.com/thought-leadership/MeitY-notifies-the-IT-Amendment-Rules-2026); [DSCI](https://www.dsci.in/resource/content/it-amendment-rules-2026); [MeitY: IT Rules 2021 as updated](https://www.meity.gov.in/static/uploads/2024/02/Information-Technology-Intermediary-Guidelines-and-Digital-Media-Ethics-Code-Rules-2021-updated-06.04.2023-.pdf)
- Takedowns (read 16 October 2026, item 52): [iPleaders: IT Rules 2026](https://blog.ipleaders.in/it-rules-2026/), the 3-hour rule; [Scroll: only senior officials may issue orders](https://scroll.in/latest/1087941/centre-amends-it-rules-to-allow-only-senior-officials-to-issue-content-takedown-orders) and [CyberPeace on the 2025 amendment](https://cyberpeace.org/resources/blogs/due-process-in-the-digital-space-a-closer-look-at-the-it-rules-2025-amendment); [JSA: preservation under rule 3(1)(g)](https://www.jsalaw.com/wp-content/uploads/2026/04/JSA-Prism-Infotech-April-2026-IT-Rules.pdf); [Bar & Bench: the Sahyog litigation](https://www.barandbench.com/news/litigation/supreme-court-stays-high-court-cases-involving-challenge-to-centres-sahyog-portal); [GitHub's government takedown policy](https://docs.github.com/en/site-policy/other-site-policies/github-government-takedown-policy)
- E-Commerce Rules and the 2026 amendment: [Trilegal: E-Commerce Rules 2020](https://trilegal.com/knowledge_repository/consumer-protection-e-commerce-rules-2020/); [Argus Partners: Amendment Rules 2026](https://www.argus-p.com/updates/updates/overview-of-the-consumer-protection-e-commerce-amendment-rules-2026/); [Bar & Bench](https://www.barandbench.com/law-firms/view-point/consumer-protection-e-commerce-amendment-rules-2026-from-consumer-disclosure-to-platform-governance)
- Dark patterns: [Department of Consumer Affairs press release, June 2025](https://consumeraffairs.gov.in/public/upload/admin/cmsfiles/pressRelease/Central_Consumer_Protection_Authority_issues_advisory_to_E-Commerce_Platforms_for_self-audit_within_3_months_to_detect_Dark_Patterns_and_ensure_its_resolutionpress_release.pdf); [IAPP](https://iapp.org/news/a/india-s-ccpa-guidelines-on-dark-patterns-welcome-signal-but-law-is-still-soft)
- Reviews: [PIB: BIS standard for online reviews](https://www.pib.gov.in/Pressreleaseshare.aspx?PRID=1882828&reg=3&lang=2)
- ASCI: [ASCI social media disclosure guidelines](https://www.ascionline.in/social/guidelines/); [Khaitan & Co on the 2021 guidelines](https://www.khaitanco.com/thought-leaderships/ASCI-releases-influencer-advertising-guidelines-for-digital-media-Effective-14-June-21-onward)
- Tax: [TaxGuru: TDS under the Income Tax Act 2025](https://taxguru.in/income-tax/tds-rates-income-tax-act-2025-1-april-2026.html); [TDSMAN: e-commerce TDS, section 393(1)](https://blog.tdsman.com/2026/07/tds-on-e-commerce-transactions-section-3931-194o/); [ClearTax: section 194O](https://cleartax.in/s/section-194o); [TaxGuru: CBDT circular on 194R](https://taxguru.in/income-tax/assessment-cbdt-circular-section-194r-tds-benefits-perquisites.html); [TaxTMI: no GST TCS without collecting consideration](https://www.taxtmi.com/article/detailed?id=16412)
- UPI: [Google Pay help: UPI limits](https://support.google.com/pay/india/answer/7359498?hl=en); [NPCI UPI masking, September 2026](https://www.techpillow.co/blog/npci-upi-phone-number-masking-privacy-dpdp-2026)
- Minors: [India Legal: the child who clicked "I agree"](https://indialegallive.com/cover-story-articles/il-feature-news/social-media-children-minor-contract-invalid-supreme-court/); [K&S: children's data under DPDP](https://ksandk.com/data-protection-and-data-privacy/child-data-protection-under-dpdp-act-parental-consent-rules/)
- TRAI DLT: [WebEngage: TRAI DLT regulations](https://docs.webengage.com/docs/trai-sms-dlt-regulations-india); [SMS Gateway Center: variable tagging from January 2026](https://www.smsgatewaycenter.com/blog/trai-dlt-mandatory-variable-tagging-sms-templates/)

---

## 6. Gaps, named (20 November 2026)

| Gap | Risk | Acting on it |
|---|---|---|
| **No answer from a lawyer or chartered accountant is recorded**: section 4's twelve questions are open, and no validation pack is in the repository | Every **Confirm** row still rests on desk research | The validation pack, before launch; questions 1 to 4 before any code depends on them |
| **The law was read on 10 October 2026**, with later rows dated where added; rule 8's quarterly re-check has not yet been run against the sources | A rule changed since (the consent-manager phase of 13–14 November 2026 has now passed) could be stated in the wrong tense or reach | The quarterly re-check, due by 10 January 2027 |
| **The licence check reads only CI's default Python environment** (section 3.15): not the `ml`, `load` or `mutation` groups, with five `ml` packages declaring licences off the list (none GPL or AGPL; every package the embeddings image installs read by hand on Linux, 20 November 2026), not pip, setuptools or wheel, not the images' system packages, not the website's or the app's packages | A copyleft licence in any of them would pass CI, and in the `ml` group it would ship in the embeddings image | A founder accepts or refuses the five `ml` licences; then the check runs over every group (`uv sync --all-groups`) with `--with-system`, and over Syft's SBOM, in CI; the frontend's packages under F302 (`docs/FRONTEND_COMPLETE.md`). Each is a CI change |
| **The store labels are not generated** (section 0, D-170), **no privacy impact assessment has the form D-188 asks**, and **no dark-pattern audit has been run** (section 3.5) | A label, an assessment or an audit asked for at launch would be written by hand, late | Each owed before launch, as section 0 says |
| **The ranking page covers two lists of four** (section 3.4) | Creator search and "like my best" rank people with no published explanation | Their sections in `docs/RANKING_EXPLAINED.md` as each next changes |
| **No grievance officer is named** (sections 3.1, 3.3, 3.4) | The IT Rules' and DPDP Rules' clocks have no person to run them | Founders, before the first real user |
| **This file does not weigh the twelve dimensions** (`docs/README.md` section 0, point 4) as the other standards do | A dimension could be missed in review | Added when the file is next raised |
