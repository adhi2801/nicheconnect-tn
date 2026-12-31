# Competitive landscape

**Version 5, 6 November 2026.** Adds the global leaders' own 2025 results (Fiverr, Upwork), Collabstr's current fees from its pricing page, Aspire's new creator portal, Later's creator-sales scale and the Indian market's 2026 figures, and credits what we built from 11 October to 6 November (section 9). Version 2 (21 September) researched about 20 platforms: Indian, global, and the free tools inside Instagram and YouTube. Version 3 (1 October) re-checked the market and turned the build list into novelties. Version 4 brings every status in line with what was built from 8 to 10 October: invitations, availability, scam protection and the UPI pay link. Every fact has a source at the bottom. Where something is our judgement rather than a fact, it says so. Section 9 says what changed in each version.

**How to read it:** sections 1–2 are the conclusion. Section 3 lists who is out there. Section 4 closes every gap they have over us; section 5 is what we have that they lack. Section 6 is the novelties next: things nobody has, each with the approval it needs.

---

## 1. The conclusion, in five points

1. **Discovery is now free and owned by the platforms.** Instagram's Creator Marketplace went worldwide at the end of January 2026, free, with no cut taken (**not found at any source on 23 December 2026**; third parties report no fee named, `PRODUCT_ONE_PAGE.md` question 3). YouTube relaunched Creator Partnerships in India in March 2026, with AI matching, media kits and creator rate cards built into YouTube Studio. On **15 September 2026 Meta took its Creator Marketing Hub worldwide**, with a messaging API for outreach, Facebook creators in the same API, and creator search through Meta's AI business assistant. Indian databases already list 1–7 million creators. **We should not compete on finding creators.**
2. **Neither Meta nor YouTube touches the deal itself.** Meta's marketplace leaves the creator's fee, the contract and the payment to the brand and the creator, outside Meta (Billo, read 23 December 2026; the quote this line once gave was **not found at any source on 23 December 2026**). The terms, the delivery, the payment and what happens when one goes wrong: **that gap is our whole product.**
3. **Every competitor that deals with payment does it by moving the money.** Collabstr holds the brand's payment until delivery. Reelax, Influencer.in, Wobb and Kofluence process payouts. We never hold or move money (CLAUDE.md constraint 1). Our answer is a **record**: who paid on time, who delivered on time, and what each side said when it went wrong. **Nobody else publishes either half of that record.**
4. **The market's trust problem is enormous and measurable.** Payment cycles run 60–90 days. Two out of three Indian Instagram creators show fake-follower inflation. 42% of brands say they have paid an influencer later found to have heavy fake followings. Both sides price in the risk. A record of real behaviour is worth more here than anywhere.
5. **Local, not by language any more.** Version 2 found nobody offering Tamil as the product's own language. On 23 September we chose English only (D-054), so that separation is given up, knowingly. What stays local is presence: one city made dense first (`docs/GO_TO_MARKET.md`), Indian formats, and a record of local deals. Regional micro-creators still earn 2–3× the engagement of metro macro-creators at about a tenth of the cost per post.

**Position, unchanged from version 1 and now better supported: Instagram and YouTube are where brands and creators meet. We are where the deal is kept honest.**

---

## 2. What "looks like a multi-million-dollar company" actually means here

This is our judgement. The research shows what the well-funded players compete on:

| What big platforms signal with | What it costs them | Where we stand |
|---|---|---|
| Huge creator databases (7M, 12M profiles) | Crawling, data deals, sales teams | **Deliberately not competing.** Meta and YouTube give this away |
| Live media kits, rate cards, instant analytics | Platform API integrations | Rate cards and media kit **built** (D-055); results read from proof **built** (D-070) |
| "Verified" badges and fraud screening | Third-party data | **Open**: built from observed reach on real deals instead of bought data (section 4) |
| Handling payouts | Money-handling licences and liability | **Never**, by design |
| Speed, reliability, no lost work | Engineering discipline | **Built and measured:** retries safe on every write; 5,879 tests at about 98% coverage (6 November), each critical rule shown to fail when broken; API fuzzing; strict types; budgets in `docs/PERFORMANCE.md` |
| Safety from scams | Trust and safety teams (Upwork and Fiverr flag off-platform moves and check links) | **Built in the product:** money requests and early contact details flagged, links only to known hosts, daily ceilings, invisible blocking (`docs/standards/trust-and-safety.md`) |
| Trust you can check | Nobody has built it | **Built:** brand payment record, creator delivery record, neutral dispute record, and a deal record nobody can quietly change (D-057, D-060) |

The honest summary: **polish is bought with money, but trust is built from facts.** On facts we are already ahead of everyone reviewed. On polish we are behind today: the frontend has been built beside the backend only since 28 October (D-141), and `docs/standards/frontend.md` sets the bar it must meet before anyone sees it. The novelties in section 6 widen the lead on facts.

---

## 3. Who is out there

### Free, inside the platforms (the real threat)

| Who | What it does | What it does not do |
|---|---|---|
| **Instagram Creator Marketplace** | Brands filter creators by audience demographics, engagement, niche and location, then invite them. **No fee named; "worldwide since January 2026" not found at any source on 23 December 2026** (the Creator Marketing Hub went worldwide on 15 September 2026). Adds an ad-performance prediction badge, similar-creator search, partnership ads (about 19% lower CPA), and native Reels affiliate links | Terms, payment, usage rights, proof and disputes are "handled separately through direct agreement" (**quote not found at any source on 23 December 2026**; Billo's guide, read that day, says the fee and contract are settled outside Meta) |
| **YouTube Creator Partnerships** (replaced BrandConnect, March 2026; live in India) | Gemini-powered brand–creator matching; creator **Media Kit**; **Desired Rates** for long-form and Shorts; **Open Calls**; paid-promotion disclosure; brand access to video metrics | The same gap: no record of whether anybody kept their side of the deal |

### India

| Who | Scale and model | Strongest feature | Gap we can use |
|---|---|---|---|
| **Reelax** | 1M+ verified creators, 4,000+ cities, 780 categories, **12 languages**; ranked No. 1 by Adgully (June 2026) | Fake-follower screening before creators appear in search; bulk payouts with zero commission | Gives brands **creators' direct phone numbers**. Moves money. No record of behaviour |
| **Qoruz** | 7M+ Indian creator profiles; regional-language filtering; powers **JioStarverse** | Audience intelligence; free influencer cost checker | Undisclosed annual pricing; marketer intelligence, not a deal-keeping system |
| **JioStarverse** (JioStar, 2025) | 500+ JioStar talent, AI insights, real-time tracking | Media-group scale and data | Marquee talent, not nano creators or local shops |
| **Influencer.in** (Social Beat, **Chennai HQ**) | 70,000+ verified influencers; manages about 2.5% of India's influencer spend | Full lifecycle: vetting, briefs, approvals, tracking, **payment processing**, reporting; Tamil and South Indian workflows | Agency-led; built for brands with agency budgets. **Our most direct competitor at home** |
| **Wobb** | 100,000+ creators, 600+ brands; app on Play and Indus stores | Barter, affiliate and small-cash campaigns; geotargeting; in-app chat; direct payouts; "Wobble" creator-to-creator collaboration; sales-tracking pixel | Moves money. No behaviour record |
| **Kofluence** | Marketplace model, AI matching, SMB-friendly | Fast campaign scaling | Discovery-first |
| **Winkl** | Micro and nano focus | Authenticity assessment, localised outreach | Campaign tooling only |
| **Plixxo** (POPxo) | 26,000+ creators; fashion, beauty, lifestyle | Niche benchmarking | Narrow niches |
| **Grynow** | Performance-based campaigns for startups | Pay-for-results framing | Performance tracking, not trust |
| **Chtrbox** | Since 2016; listed on BSE SME in late 2025 | Enterprise credibility | Enterprise pricing |
| **Collab** (parkyou) | App for Indian small businesses and creators | **District-level** creator filtering; paid or barter; restaurants invite local food creators | Discovery plus campaigns; no record of behaviour |
| **Katha IGNITE** | Tamil Nadu micro-creator "packs" | A Tamil creator roster, sold as an agency | A service, not a product |

**Indian pricing:** SaaS subscriptions of **₹25,000 to ₹3 lakh a month**, or **8–15% of campaign spend**. Qoruz does not publish its prices.

### Global

| Who | Model | Price | Feature worth copying |
|---|---|---|---|
| **Collabstr** | Open marketplace: creators list fixed-price packages, brands buy them | 10% of each order from the brand on Free and Pro, 5% on Premium, **and 15% of the creator's payout** (its pricing page, read 6 November 2026); plan prices differ between sources | Creator **packages** with upfront prices; **influencer price calculator**; fake-follower checker; briefs with priced applications; one-click post analytics. Holds the brand's payment until delivery |
| **Passionfroot** | Creator "storefront": a live, bookable media kit | 15% take rate on its network; 5% on storefront bookings | **A media kit a brand can book through**, instead of a PDF sent over email |
| **Beacons** | Link-in-bio + media kit builder | Freemium | **Live** stats that update themselves |
| **Aspire / Upfluence / CreatorIQ** | Enterprise relationship and discovery suites | $795 to $3,000+/month; Aspire's Essentials from $2,299 a month plus $2,000 onboarding, by Collabstr's account | Enterprise reporting depth; not our market. Aspire rebuilt its creator portal in March 2026 to cut the back-and-forth before a collaboration (Influencer Marketing Hub) |
| **Fiverr** (freelance, global) | Takes 27.7% of what buyers spend (2025); revenue $430.9 m, its services line (ads, subscriptions, software) up 50.9% while marketplace revenue fell 1.8% (results and Form 20-F, February 2026) | Public | **Dynamic matching** on a knowledge graph of client, talent, scope and order; a graph neural network cut cancellations 7% in first tests (investor materials). The measure, cancellations per match, is worth copying (`docs/BACKEND_COMPLETE.md` item 103) |
| **Upwork** (freelance, global) | About 19% to 20% of what clients spend; revenue $787.8 m in 2025, gross margin 77.8%; ads and subscriptions up 24% in Q4 2025 | Public | Shows freelancers whether a **client's payment method is verified** and its hiring history: our brand payment record goes further, from what brands actually did (D-027) |
| **Later** (with Mavely, creator selling) | Affiliate network bought in 2025; says a $2.4 billion yearly run rate of sales through creators (company release, December 2025) | Private | Creator-led selling is the larger market; Later holds and pays out the money, which we never do (`docs/research/MONEY_AT_SCALE_2026.md` section 3) |

---

## 4. Closing every gap: beaten, not matched

**Updated 10 October 2026, status checked against the code.** The goal is not
to be one more platform with the same list. Every feature a competitor has is
a gap to close **with something theirs cannot do**, or a deliberate refusal
for a stated reason. Matching them is the floor, never the target.

| Their feature | Who has it | Us, today | How ours beats theirs | What is left |
|---|---|---|---|---|
| **Rate card and media kit** | YouTube, Collabstr, Passionfroot, Beacons | **Closed** (D-055) | Price **and** the creator's delivery and payment record on one link; theirs show a price with nothing behind it | Nothing |
| **Price guidance** | Collabstr calculator, Qoruz, YouTube Desired Rates | **Closed, step 1** (D-056) | Published prices, five creators or nothing, with the sample size shown; theirs are estimates | Step 2: agreed fees from real deals, which only we hold |
| **Bulk payouts** | Reelax | **Closed, our way**: bulk "mark paid" with payment references | The same speed for a brand paying many creators, without us ever touching the money, so no licence, no float, no risk to the creator | Nothing. Moving money stays refused (constraint 1) |
| **AI matching** | Kofluence, YouTube (Gemini), JioStarverse | **Closed, both ways** (Phase D) | Every match says **why**: shared niches, city, accepted deals; theirs are black boxes | Nothing |
| **Audience size and stats** | Everyone | **Half**: self-reported, dated, labelled (D-055) | A number with its date and its source, never passed off as verified | Observed numbers from proof (below), then platform-verified |
| **Campaign results** | Wobb, Collabstr, Influencer.in, JioStarverse | **Closed, switched off** (D-070) until the validation pack allows a processor | Read from every proof, checked against the creator's own claims, **sealed** so nobody changes them later. Nobody has results inside a tamper-evident deal record | The validation pack; then *stated against observed* on the Passport (section 6) |
| **Campaign report** | Later (CSV and PDF exports), Aspire, CreatorIQ, Influencer.in | **Closed** (D-088) | Every line carries the deal record's seal and the date an outside authority stamped it, so the boss can check nothing was edited afterwards. Money said to be sent is shown apart from money confirmed, and results are labelled as read from screenshots. Theirs are dashboards nobody can check | A PDF made on the server, only if pilot brands ask |
| **Inviting a creator** | Instagram Creator Marketplace, impact.com, Skeepers | **Closed** (D-084) | A repeat of an earlier deal arrives with its memo already drafted from the agreed terms; a creator declines with a reason the brand sees; 25 unanswered invitations per campaign and 100 a day per brand stop spraying; a block ends it for good | Nothing |
| **Bookable availability** | Passionfroot (bookable slots) | **Closed, our way** (D-083) | One "booked until" date that search and matching rank by, rather than a calendar a reel creator does not keep | A slot calendar, only if pilot creators ask |
| **Scam protection** | Upwork, Fiverr | **Closed** (items 57 to 60) | Built into each feature, not a moderation queue: flags on fee requests and early contact details, links only to known hosts, invisible blocking | Nothing |
| **Paying the creator conveniently** | Collabstr, Reelax, Wobb (they move the money) | **Closed, our way, switched off** (D-085) until the consent notice exists | A code the brand scans with its own UPI app (D-266), so the money goes bank to bank and never through us: no licence, no float, no risk | The validation pack's notice; a real-phone test |
| **Fake-follower screening** | Reelax, Collabstr, Winkl | **Open** | Planned to go further: not a score bought from a data vendor, but observed reach on real deals against stated reach (from results, above), which a bought follower cannot fake | Results first, then a decision on outside data |
| **Disclosure check** | BigBang.Social, ASCI's tool | **Half**: the creator's confirmation is recorded | Checked at proof time and sealed with the proof, so a dispute shows what was declared | **Validation pack** (constraint 6) |
| **In-app chat** | Wobb, Collabstr, Passionfroot | **Built (D-128)** | Deal notes, each sealed onto the deal record by its fingerprint in an append-only table, so either side can prove what was said; WhatsApp for the rest of the talk. Their chats prove nothing | None |
| **Saved creator lists** | Modash ([bulk-saving to lists](https://help.modash.io/en/articles/10484801-how-to-bulk-save-creators-to-lists), read 26 October 2026), Upfluence, GRIN | **Built (D-129)** | Each creator on a list carries their delivery record, what happened on their deals, beside the name; and a list shows only creators the brand could still find in search, so it is never a way round a block, a takedown or an unpublished Passport | Sharing with a brand's team waits on team seats (item 13) |
| **New-campaign alerts** | Collabstr distributes a live campaign to the creators it matches ([post a campaign](https://collabstr.com/features/post-campaigns/), read 26 October 2026); TikTok One posts open opportunities ([TikTok One for creators](https://ads.tiktok.com/help/article/about-tiktok-one-for-creators)) | **Built (D-130)** | Matched to terms the creator chose and can change, not ones the platform guessed; at most 20 a day, never across a block, never from a suspended or withheld brand | Delivery outside the app waits on push (E1) |
| **Barter shipment tracking** | GRIN tracks delivery ([gifting](https://grin.co/product/influencer-gifting-platform/)); Kyra and Billo show a "received" the creator sets ([Kyra](https://kyra-product.beehiiv.com/p/ready-ship), [Billo](https://help.billo.app/en/articles/6157646-how-to-share-tracking-information-with-your-creators)), read 26 October 2026 | **Built (D-131)** | Both the shipment and the creator's "received" are sealed onto the deal record, a correction included, so either side can prove what was sent and said; we never hold the address | Courier status fetched from the courier, if a founder decides on an outside service |
| **Content library with usage-rights expiry** | impact.com filters content by rights expiry ([help](https://help.impact.com/brand/what-would-you-like-to-learn-about/creator-program/working-with-creators/manage-and-view-your-hired-creators-content)); The Cirqle shows rights timelines ([blog](https://thecirqle.com/blog-post/smarter-usage-licensing-rights)), read 26 October 2026 | **Built (D-132)** | The window comes from the memo both sides accepted and the record sealed, not a date typed into a dashboard, and approval by the clock counts without anyone opening the deal | Partnership-ad permissions (item 37), and reminders before a window ends once delivery exists (E1) |
| **"Similar creators"** | Meta's Creator Marketplace ranks on past partners and predicted ad performance ([Social Media Today](https://www.socialmediatoday.com/news/meta-announces-discovery-improvements-for-creator-marketplace/811058/), read 26 October 2026) | **Built (D-133)** | Starts only from creators who finished a deal with the brand, paid and confirmed or barter approved; names which one each result is most like; carries each result's delivery record; never crosses a block, a takedown or the brand's own other side | Approximate search (HNSW) once real embeddings need it, after measuring recall |
| **Draft approval before posting** | Later ([drafts](https://help-influence.later.com/hc/en-us/articles/20462392094871)), Upfluence ([request drafts](https://help.upfluence.co/en/articles/8159804-how-to-request-and-manage-draft-from-influencers)) and Tid.al offer it (read 26 October 2026) | **Built (D-140), files next** | An agreed term, sealed with the deal; what was approved is fingerprinted and named by the proof that follows; silence approves on the agreed clock, so a quiet brand cannot hold the creator up | Files on a draft (piece 2) |
| **Access for assistants and agents** | GitHub's fine-grained tokens: one owner, chosen permissions, 1 to 366 days or none, 50 an account ([GitHub docs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens), read 27 October 2026). No creator marketplace we found offers agent access | **Built (D-138)** | Denied by default, route by route, and proven over every route; never money, identity or account control; at most 90 days, never forever; made only with a code from the phone, the owner always told | An MCP server on OAuth 2.1 (item 41) |
| **Search in plain words** | TikTok One's Creator AI Search, launched 13 May 2026: describe creators or paste a brief, a model returns a shortlist ([PPC Land](https://ppc.land/tiktok-one-launches-creator-ai-search-and-revamps-its-partner-tools-in-2026/), [TikTok newsroom](https://newsroom.tiktok.com/tiktok-world-2026-au?lang=en-AU)); Modash's AI search ([Modash, 8 December 2025](https://www.modash.io/blog/ai-influencer-discovery-tools)); both read 5 November 2026 | **Built (D-158)** | Every filter names the words it came from, and what was not understood is shown, never guessed; the same words always read the same way; nothing leaves our servers; the results are ordinary search, so every number on them is the creator's dated statement or a verified one | A whole month or a range of days free; pasting a brief (item 40's drafter could feed it) |
| **Reviews after a deal** | Airbnb and Upwork run 14-day double-blind reviews ([Hostfully on Airbnb](https://www.hostfully.com/blog/airbnb-review-policy/), [Upwork](https://support.upwork.com/hc/en-us/articles/211062188-Leave-Feedback-on-a-Contract), read 26 October 2026); Collabstr has star reviews | **Built (D-136)** | Only from real, finished deals; sealed so nobody edits or buries one; hidden until both answered; always beside the delivery and payment records it can never override, with how many partners it rests on | Moderation grounds, a Confirm item |
| **First-party audience numbers** | Modash and Qoruz estimate audiences from outside data; Meta's own marketplace reads its own platform | **Piece 1 built (D-134), switched off** | Counts read with the creator's consent from Instagram and YouTube themselves, dated, shown beside what the creator said rather than replacing it, so stated against observed (item 83) becomes possible; one channel can belong to only one creator | Piece 2 (daily refresh, display), then Meta App Review and Google verification |
| **Affiliate and sales tracking** | Wobb pixel, Instagram affiliate | **Open** | Planned: commission deals (already a campaign type) with sales sealed in the record, so a brand cannot under-report and a creator cannot over-claim | A decision on link tracking |
| **Creator collaborations** | Wobb "Wobble" | **Open** (E5) | Planned: group deals where each creator's delivery and payment stays individually on record; theirs blur who delivered | A model for group applications |

**Score on 12 October 2026:** of sixteen, **ten closed** (two of them built
and switched off until the validation pack answers), two half, four open.
The campaign report joined on 12 October (D-088; Later's exports:
[help-influence.later.com](https://help-influence.later.com/hc/articles/20462357864599),
checked 12 October 2026). On
1 October it was four closed of eleven. Every open one has a stated way to
beat, not match.

## 5. What we have that they do not

Status checked against the code, 10 October 2026.

| Ours | Status | Why nobody else has it |
|---|---|---|
| **Brand payment record**: on-time share, median days to pay, unpaid deals, and debts owed now that "new" cannot hide | Built (D-034) | Platforms that move money have no reason to show a brand's record. Platforms that don't have no data |
| **Counter-offers on the record**: both sides name a figure, 3 each, the agreed one carried into the memo and shown beside any change | Built (D-123) | Upfluence (rework of 20 February 2026) lets creators counter without declining; JoinBrands only higher-level creators, capped at 5x; neither carries the figure into a contract with the change shown, and Collabstr and TikTok One leave it to chat (read 25 October 2026) |
| **Creator delivery record**: delivered, on time, disclosure confirmed, no-shows counted by the calendar | Built (D-038, D-039) | Collabstr has star reviews, which are opinions. Nobody records what actually happened |
| **A deal record nobody can quietly change**: append-only, chained, stamped daily by outside timestamp authorities, checkable by anyone with the export | Built (D-057, D-060) | Every competitor's history is rows it can edit |
| **Proof as files, cleaned of location and hidden data, sealed in the record** | Built (D-065, D-066, D-067) | Others keep files as uploaded, or keep links that die with the post |
| **Results read from proof, checked against the creator's own claims, sealed** | Built, switched off until the validation pack (D-070) | Results elsewhere need a platform connection or an agency; nobody checks them against the creator's stated reach |
| **Neutral dispute timeline** both sides can export | Built (D-035) | Others either judge disputes or have none |
| **Deal memo with an agreed date and an approval clock** | Built (D-024–D-026, D-039) | Contracts elsewhere are enterprise features |
| **Matching that explains itself, both ways** | Built (Phase D) | Kofluence, YouTube and Meta match with a black box |
| **Fair-rate guidance**: published prices, five creators or nothing | Built (D-056) | Calculators elsewhere estimate |
| **Retry-safe on every write** (patchy 4G) | Built (D-040) | Invisible, until a duplicate campaign or a false "already done" costs a user |
| **Consent-first public Passport**, no contact details | Built (D-036) | **Reelax hands out creators' phone numbers.** We never will |
| **Why-am-I-rejected feedback** with sample sizes | Built (D-041) | Nobody tells creators the pattern behind their rejections |
| **Records that say how broad they are**: how many different brands or creators a record rests on | Built (item 61) | A perfect record from one partner is how records are faked; nobody else shows the breadth behind the number |
| **Blocking nobody can see**, respected in every search, match and invitation | Built (item 59) | Platforms block messages; ours removes each from the other's whole marketplace, and the blocked side cannot tell |
| **Where a creator is paid cannot be quietly changed**: a code for that exact UPI ID, then 24 hours before brands see it, with an alert and a one-tap cancel (added 17 October); from a login at least a week old, a first ID included, whatever was removed before it (24 December, D-246) | Built (item 82, D-107) | Upwork holds a new withdrawal method for 3 days; GitHub's "sudo mode" opens a window for any change. Ours ties each code to one change, and brands keep paying the old ID during the wait |
| **Passkeys that make a SIM swap useless**: once you have one, only it approves a risky change, and passkey-only sign-in shuts code logins off; a lost key means a 7-day reset any sign-in with a passkey cancels (added 18 October) | Built (item 79, D-113), off until the domain exists | WhatsApp and Google offer passkeys for login. Ours also signs the exact change it approves, so an approval tricked out of someone for one change cannot be spent on another |
| **Changing your phone number cannot make a takeover permanent**: a login at least a week old (added 18 October, D-109), a code from each number, then 72 hours in which the old number still logs in and the owner can cancel with no code; then every session ends and the old number is let go (added 17 October) | Built (item 80, D-108) | WhatsApp's change-number needs both numbers but is instant and cannot be undone; banks make you visit a branch. Ours waits long enough for a SIM swap to be reversed, and a number left behind and reissued by the carrier reaches a new account, never the old one. A lost number moves from an old login, and the real owner cancels it just by logging in (D-110) |
| **Where you are logged in, and ending a session that is not yours** (added 24 October): each session with what its app said it is and when and how it signed in; one ended at once, its tokens refused on their next request; ending another needs a code for that exact session, so an intruder cannot throw the owner out; a sign-in from another device leads the attention list | Built (item 81, D-114) | Google, WhatsApp and GitHub list sessions and sign them out. None of the help pages we read (24 October) ties ending one to a check for that exact session, and ours also says how each signed in, so a phone-code login among passkey ones stands out. Honestly this is mostly table stakes, done thoroughly; Google also shows an approximate place, which we chose not to keep |
| **A borrowed brand name cannot publish** (added 24 October): a name that reads as a curated brand's, by Unicode's own confusable test (so a Cyrillic letter, an invisible space or "Official India" does not hide it), or that mixes alphabets, is flagged to creators beside the name and cannot publish a campaign until it verifies that brand's domain. A small brand here gets the warning too, once its verified domain spells its name, and can never use it to stop another (D-248) | Built (item 75, D-118, D-248) | Instagram and Meta verify accounts with a badge after review; the marketplaces we reviewed say nothing of look-alike brand names. Google Ads refuses a business name that is not the domain or the advertiser's recognised name (support.google.com/adspolicy/answer/14847993, read 24 December 2026), after its own review of the advertiser. Ours ties the name to the domain the real brand controls, checked on every read with no papers sent, and says the facts instead of a badge |
| **A Passport search engines can read** (added 24 October): a sitemap feed and schema.org ProfilePage markup of only what the creator published, switched on once the consent notice says so | Built, off (item 85, D-121) | Indian creator platforms keep profiles behind logins; Interview Coach AI, the founder's earlier project, renders in the browser and search engines see only its title (measured 1 October). Ours gives Google and AI search a dated, consented, structured record |
| **A deal with a brand that is not here yet** (added 18 November): the creator sends the terms and a link to the brand's WhatsApp number; the brand reads the creator's public name and the terms, and accepts with a code sent to that number, which makes its account and the agreed deal, sealed on the record from the creator's proposal on; "stop these" at the link, with no account needed | Built, switched off until its notice wording exists (item 149, D-189) | Upwork's Direct Contracts, the closest (read 12 November 2026; its pages refused automated reads again on 18 November), make the client create an account, verify themselves and put the project's money into Upwork first, for a fee of about 5%. Here there is no sign-up form, no money through us and no fee, and either side can check the sealed record |
| **No cut of any deal** | By design | We never touch the money (constraint 1). How we earn: `docs/REVENUE_RESEARCH.md`, a founder decision |

---

## 6. Novelties next: things nobody has

Version 2's build list is done: rate cards (D-055), fair-rate guidance (D-056), bulk mark-paid with payment references, results from proof (D-070) and matching (Phase D) are built; the disclosure check waits on the validation pack. What comes next is not catching up but **things no competitor reviewed has**. Ranked by what they add to trust, then by cost. **Nothing here is approved.**

| # | Novelty | Why nobody has it | Needs |
|---|---|---|---|
| 1 | **Stated against observed on the Passport**: "says 12,000 average views; median reach read from proof across 9 deals, 10,400" | Needs both a creator's own claims and sealed results from real deals; only we hold both | Results from proof switched on; a decision (it touches the public Passport) |
| 2 | **Camera signatures checked before cleaning**: a proof photo signed by its camera (C2PA Content Credentials) is checked first, and "unedited since capture" is sealed in the record; then the file is cleaned as now | Pixel 10 phones sign every photo; Instagram strips the signatures on upload; our cleaner would strip them too. **Adoption is small today** (Samsung signs only AI-edited images; under 1% of news images carry it), so this is an edge, not a fix | **Waits** (D-071): Pixel holds about 4% of India's ultra-premium segment and our creators use budget Android phones, so almost no proof photo would carry a signature. Revisit when budget phones sign photos |
| 3 | ~~A deal receipt anyone can check~~ | **Declined** (D-071): a deal is private between its two parties | — |
| 4 | **A free quarterly city rate summary**, from anonymous aggregates | We hold published and agreed prices; journalists, agencies and AI search cite it | City figures are built (D-078); the quarterly summary itself is `docs/GO_TO_MARKET.md` section 7 |
| 5 | **Fake-follower signals from observed reach**, not bought data | Observed reach on real deals cannot be bought | Results from proof with real data |
| 6 | **Structured deal notes that join the record**, in place of chat | Chats prove nothing; a note in the record does | A product decision |
| 7 | **Feedback revealed only when both sides have answered**, if feedback is ever added | Removes retaliation, the flaw of two-sided reviews | `docs/PSYCHOLOGY_AND_TRUST.md` section 3 |
| 8 | **A notification budget and quiet hours** | Competitors compete for attention; we respect it | **Built** (D-079) |
| 9 | **Answers inside the phone's assistant**: "has Chennai Bakes paid me?" | Android AppFunctions and iOS App Intents call our API | `docs/PLATFORM_AND_TECH_PLAN.md` A11; Watch |

Novelties 1, 4 and 7 are now items 83, 84 and 77 of `docs/BACKEND_COMPLETE.md` (D-097), with 32 more from the 2026 research in its section 3.11.

**What to deliberately not build:** an internet-wide creator database; anything that holds or moves money; exposing contact details; star ratings or reviews in place of the records (opinions can be bought, dated facts cannot); any of the 13 dark patterns India bans (`docs/PSYCHOLOGY_AND_TRUST.md` section 2); an install wall.

---

## 7. The problem we are built on

This still holds, and version 2 adds evidence:

- Payment cycles in Indian influencer marketing typically run **60–90 days**. Nano and micro creators are hit hardest, precisely who we serve.
- Creators who have been burned start **quoting higher prices or demanding deposits**. Brands already pay for late payment, as a risk premium.
- On the other side, **42% of brands** report having paid influencers later found to have heavy fake followings, and nearly two-thirds of Indian Instagram profiles show more than 60% fake followers.
- **Both sides are pricing in each other's risk.** A record of real behaviour lowers that price for everyone who behaves well. That is the commercial argument for this product.
- The market is growing about 25% a year toward **₹3,375–5,000 crore**, and **87% of Indian brands** keep a dedicated creator budget. South India is driving the shift to regional creators.

## 8. The compliance ground is moving

This is recorded for awareness, **not as rules for our product**: constraint 6 says compliance details come from the validation pack, never from research like this. The whole legal map, with what each rule asks of us, is `docs/standards/legal.md`. According to the sources, ASCI updated its influencer guidelines for 2026:

- Disclosure is required for any material connection, including free products and affiliate commissions, not only payment.
- The disclosure is expected near the start of a caption, and within the first seconds of a video.
- AI and virtual influencers have specific rules.
- A platform's own "paid partnership" tag may not be enough on its own.
- Monitoring and penalties are increasing.

Our `disclosure_confirmed` records the creator's statement. Whether that is enough is a validation-pack question.

## 9. What changed in each version

**Version 5 (6 November 2026):** the leaders read from their own results: Fiverr's and Upwork's 2025 figures, the creator platforms' fees, Later's creator selling, India's market at about ₹3,000 to 3,500 crore in 2025 growing about 22% a year (Kofluence) inside a creator economy EY puts at ₹12,500 crore in 2024. Built since version 4, each against a named competitor in section 4 or 5: passkeys (D-113) and where you are logged in (D-114); account deletion (D-122); counter-offers (D-123); deal notes (D-128); saved creator lists (D-129); the content library (D-132); "like my best" (D-133); feedback revealed only when both answer (D-136); draft first (D-140, D-144); team seats and handing a brand over (D-148, D-150); creator search in plain words (D-158); festival templates for every faith and none (D-161, D-165); the brief drafter (D-156); matching by meaning and exact words fused (D-167, D-173). How we could earn at the leaders' scale without their cut: `docs/research/MONEY_AT_SCALE_2026.md`.

**Version 4 (10 October 2026):** built since version 3, each beating a named competitor:
- invitations and repeat deals (D-084), beating Instagram's, impact.com's and Skeepers';
- one-date availability (D-083), against Passionfroot's slots;
- scam protection inside each feature (items 57 to 60), against Upwork's and Fiverr's moderation;
- breadth behind every record (item 61);
- a UPI code to scan that never touches the money (D-085, D-266, switched off).

Results from proof moved from proposed to built (switched off). The score is nine closed of fifteen, up from four of eleven.

**Version 3 (1 October 2026):** Meta's Creator Marketing Hub went worldwide on 15 September 2026, still leaving the deal to the two parties; Tamil as the product's language was dropped (D-054); version 2's build list is built, so section 6 is now novelties; section 4 became a plan to close every gap; camera signatures (C2PA) found to be stripped by our own cleaner, which section 6 turns into a novelty.

**Version 2 (21 September 2026):**

| Version 1 said | Version 2 finds |
|---|---|
| "Nobody is serving regional-language creators properly" | **Too strong.** Qoruz and Reelax filter by up to 12 languages, and Social Beat runs Tamil campaigns. The gap is narrower but real: *language as the product's language*, not as a filter |
| 8 competitors | About 20, including **YouTube Creator Partnerships**, **Reelax** (No. 1 in India, June 2026), **Influencer.in** (Chennai), **Wobb**, **JioStarverse**, **Collab**, **Passionfroot** |
| Global platforms cost $795–3,000/month | Indian ones too: ₹25,000 to ₹3 lakh a month, or 8–15% commission |
| Creator delivery record was the top recommendation | **Built** (D-038), and the undated-deal loophole closed (D-039) |

## 10. What this file does not know

- **No brand or creator has been asked** what they use and pay today; every competitor's place here is from desk research (`docs/research/README.md`, the people kit).
- **Indian players' finances are not public** for FY25; their scale is their own claims.
- **Plan prices** for Collabstr, Aspire and others differ between sources; the fees above are from the pricing page itself, the plan prices are not.
- **Market sizes** come from Kofluence (a platform with a stake) and EY; neither publishes its method in full.

---

## Sources

Added in version 5 (read 6 November 2026): [Fiverr, Q4 and full year 2025](https://www.fiverr.com/news/fiverr-q4-earnings-2025); [Fiverr Form 20-F FY2025](https://www.sec.gov/Archives/edgar/data/0001762301/000117891326000858/zk2634486.htm); [Fiverr investor materials](https://investors.fiverr.com/static-files/5e59fc89-3813-4dac-b215-bb031c76c761); [Upwork Q4 2025 call](https://www.fool.com/earnings/call-transcripts/2026/02/09/upwork-upwk-q4-2025-earnings-call-transcript); [Upwork vs Fiverr, 2026](https://www.upwork.com/resources/upwork-vs-fiverr); [Collabstr pricing](https://collabstr.com/pricing); [Aspire's creator portal, March 2026](https://influencermarketinghub.com/aspire-updated-creator-portal-for-brand-creator-matching/); [Later and Mavely, December 2025](https://www.pulse.bot/b2b-growth/news/later-surpasses-24-billion-annual-gmv-run-rate-and-more-than-250-million-in-cumulative-creator-payou-199ba553-c7e7-4856-a4b9-bca19aafcf7e/); [Kofluence 2026 report](https://www.campaignindia.in/article/kofluence-report-tracks-creator-economy-s-formal-shift/4xrn0g9cve1s8tcd4m0revck5k); [EY on India's creator economy, May 2025](https://www.exchange4media.com/digital-news/indias-creator-economy-set-to-touch-rs-500-billion-by-2030-ey-143175.html).

Version 4:

- [impact.com: joining creator campaigns by invitation](https://help.impact.com/partner/what-would-you-like-to-learn-about/campaigns/creator-campaigns/join-creator-campaigns), [Skeepers: inviting creators](https://help.im.skeepers.com/hc/en-us/articles/19688984132252-How-do-I-invite-creators-to-my-campaign)
- [Upwork: how to identify scams, 2026](https://www.upwork.com/resources/upwork-scams)
- [Passionfroot (TechCrunch)](https://techcrunch.com/2024/10/21/passionfroot-is-building-a-platform-for-brand-and-creator-colloboration-with-a-focus-on-b2b-sector/)

Version 3:

- [Meta enhances Instagram and Facebook tools for creator collaborations](https://www.buzzincontent.com/news/meta-enhances-instagram-and-facebook-tools-for-creator-collaborations-11069426), [Meta Ads updates, September 2026](https://adsuploader.com/blog/meta-ads-updates), [Instagram Creator Marketplace, 2026 (Grynow)](https://www.grynow.in/blog/instagram-creator-marketplace.html)
- [Reelax using AI to fix India's influencer bottlenecks (ANI, August 2026)](https://aninews.in/news/business/reelax-influencer-marketing-platform-is-using-ai-and-automation-to-fix-indias-influencer-marketing-bottlenecks20260817122554/), [Kofluence 2026 report](https://www.adgully.com/post/15568/kofluence-launches-2026-influencer-marketing-report)
- [C2PA adoption in 2026: hardware and verification reality](https://www.softwareseni.com/c2pa-adoption-in-2026-hardware-platforms-and-verification-reality/), [Google Pixel 10 Content Credentials](https://c2paviewer.com/articles/google-c2pa-pixel-10), [Content Credentials on Instagram and other platforms](https://www.lumethic.com/en/articles/content-credentials-social-media-platforms), [Content Credentials (Wikipedia)](https://en.wikipedia.org/wiki/Content_Credentials)

Version 2:

- [Instagram Creator Marketplace — brand guide, partnership ads and API (2026)](https://www.storika.ai/guides/instagram-creator-marketplace)
- [Instagram Creator Marketplace — what it is (2026)](https://www.inro.social/blog/instagram-creator-marketplace)
- [Instagram Reels native affiliate commerce (2026)](https://joinbrands.com/blog/instagram-shop-2026/)
- [YouTube Creator Partnerships replaces BrandConnect in 7 markets](https://ppc.land/youtube-creator-partnerships-replaces-brandconnect-in-7-markets/)
- [YouTube Creator Partnerships — India help page](https://support.google.com/youtube/answer/9385307?hl=en&co=GENIE.CountryCode%3DIN)
- [Reelax — platform](https://getreelax.com/), [verified database](https://getreelax.com/find-influencers/), [payouts](https://getreelax.com/influencer-payouts/)
- [Top 10 influencer marketing platforms in India (Adgully, 2026)](https://www.adgully.com/post/17224/top-10-influencer-marketing-platforms-in-india-2026)
- [JioStar launches JioStarverse](https://www.exchange4media.com/digital-news/jiostar-launches-jiostarverse-a-data-led-influencer-marketing-platform-143219.html), [powered by Qoruz](https://mediabrief.com/jiostar-launches-jiostarverse/)
- [Social Beat — influencer marketing](https://www.socialbeat.in/influencer-marketing/), [company profile](https://www.crunchbase.com/organization/social-beat), [Influencer.in](https://www.influencer.in/)
- [Wobb on Google Play](https://play.google.com/store/apps/details?id=ai.wobb&hl=en_US), [Wobb on Capterra](https://www.capterra.com/p/10009964/Wobb/)
- [Kofluence on the App Store](https://apps.apple.com/in/app/kofluence-influencer-platform/id1488194664)
- [Collab — for Indian businesses and creators](https://collab.parkyou.in/)
- [Katha IGNITE — Tamil Nadu micro-influencers](https://katha-ads.com/blog/top-10-micro-influencers-in-tamil-nadu-and-the-tamil-creator-pack/)
- [Top 15 influencer marketplaces in India (DGTLmart)](https://dgtlmart.com/blog/top-15-influencer-marketplaces-in-india-2025/)
- [Qoruz pricing](https://qoruz.com/pricing), [Qoruz review and pricing](https://ainfluencer.com/qoruz/)
- [Influencer pricing in India, 2026](https://upgrowth.in/influencer-marketing-pricing-india-2026/)
- [Collabstr on Capterra](https://www.capterra.com/p/203391/Collabstr/), [Collabstr review 2026](https://ainfluencer.com/collabstr/)
- [Passionfroot for creators](https://www.passionfroot.me/creators), [Passionfroot review](https://www.creatorstackclub.com/software/passionfroot)
- [Beacons media kit builder](https://beacons.ai/i/app-pages/media-kit)
- [Regional creators and South India (afaqs)](https://www.afaqs.com/news/advertorial/indias-influencer-marketing-is-racing-toward-3375-crore-and-south-india-is-driving-the-shift-to-regional-creators-12144842), [₹5,000 crore led by regional stars (Deccan Chronicle)](https://www.deccanchronicle.com/business/indias-influencer-marketing-boom-industry-nears-5000-crore-as-regional-creators-rise-1970876)
- [Fake followers among Indian influencers (Business Standard)](https://www.business-standard.com/india-news/what-part-of-insta-influencers-followers-are-fake-answer-will-shock-you-124041900840_1.html), [Fake followers in India, 2026](https://gmtalentsnetwork.com/fake-followers-in-india/), [Influencer fraud statistics 2026](https://autofaceless.ai/blog/influencer-fraud-statistics-2026)
- [ASCI influencer disclosure tool](https://www.ascionline.in/social/tools/), [ASCI 2026 guidelines explained](https://www.sansalegal.com/post/asci-influencer-advertising-guidelines-2026-disclosure-rules-for-paid-content-and-ai-influencers)
- [Influencer marketing in India, 2026 (Board Infinity)](https://www.boardinfinity.com/blog/influencer-creator-marketing-2026/)

Carried from version 1:

- [India's creator economy: broken payments as the bottleneck](https://www.thereelstars.com/tech/indias-creator-economy-is-booming-but-broken-payments-are-becoming-its-biggest-bottleneck/)
- [Creator payment SLAs: fixing late pay](https://www.influencers-time.com/creator-payment-slas-fixing-late-pay-before-it-costs-you/)
- [Collabstr vs Aspire vs CreatorIQ, 2026](https://collabstr.com/blog/collabstr-vs-aspire-vs-creatoriq)
- [Influencer platform cost comparison](https://collabstr.com/blog/influencer-marketing-platforms-cost-comparison-upfluence-alternatives)
