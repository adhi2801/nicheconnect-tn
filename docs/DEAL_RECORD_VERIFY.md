# Checking a deal record yourself

**What this is:** how anyone, a brand, a creator or their lawyer, checks a deal's record without trusting us. **Who reads it:** the parties to a deal, and whoever changes `app/modules/deal_memo/record_service.py`, `merkle.py`, `anchor_service.py` or `timestamp_authority.py`, which must keep it true.

**Checked against the code on 7 December 2026** (audit C14, `docs/BACKEND_COMPLETE.md` section 2a), claim by claim: the seal's prefix `deal-record/v1` and its starting value of 32 zero bytes (`record_service.py`, `record_models.py`); the canonical JSON (keys sorted, no spaces, UTF-8 unescaped, keys in ASCII, whole numbers only and none beyond 2**53 - 1) and the eight sealed fields; `actor_account_sha256` as the plain SHA-256 of the account id as text; the tree's leaf (the deal's id as 16 bytes, then its seal) and RFC 6962's 0x00 and 0x01 prefixes (`merkle.py`, `anchor_service.py`); DigiCert and Sectigo as the two authorities (`anchor_models.py`); restamping for 7 days (`RESTAMP_DAYS`); the 409 from the proof route (`record_router.py`); and the named test (`tests/modules/deal_memo/test_deal_record_api.py`). The benchmark is Certificate Transparency (RFC 6962 and its successor RFC 9162, December 2021): an append-only record anyone can check without trusting its keeper. Section 8 says where we meet it and where we fall short.

Every deal on the platform has a record: each step (sent, accepted, work
submitted, paid, and so on) is an entry, and each entry is **sealed** with a
SHA-256 fingerprint that covers the entry before it. If anyone changes,
removes or reorders an entry, the seals stop matching (D-057).

We check the seals ourselves and report the result as `intact`. **You do not
have to take our word for it.** This page shows how to check them with
nothing but the record and Python's standard library.

## 1. Get the record

Either of these works:

- `GET /api/v1/deal-memos/{memo_id}/record`, as the brand or the creator of
  that deal; or
- your data export (`POST /api/v1/me/exports`, then its download, D-111), section `deal_record`, which
  holds the same entries for every deal you are part of.

**Keep `latest_seal`.** It is the one number that lets you catch a rewrite
later (section 4).

## 2. How each seal is made (version `deal-record/v1`)

For each entry, in order of `sequence`:

1. Build this object from the entry:

   ```json
   {
     "deal_memo_id": "...",
     "sequence": 1,
     "kind": "memo_sent",
     "actor_role": "brand",
     "actor_account_sha256": "...",
     "occurred_at": "2026-09-26T06:30:00.000000Z",
     "recorded_at": "2026-09-26T06:30:00.000000Z",
     "facts": { }
   }
   ```

   Copy every value exactly as it appears. The times are already in the
   spelling the seal uses: UTC, to the microsecond, ending in `Z`.

2. Turn it into bytes: JSON with **keys sorted at every level, no spaces**,
   UTF-8. (This is RFC 8785's canonical form for these values. The record
   never contains decimals, every key is in ASCII and every whole number is
   at most 2**53 - 1, so there is only one way to write it, and it is the
   same in any language that follows RFC 8785. The service refuses to seal
   anything outside those rules, and a test checks our bytes against a
   reference written from RFC 8785: `tests/modules/deal_memo/test_record_properties.py`.)

3. The seal is `SHA-256( "deal-record/v1\n" + previous_seal + those bytes )`,
   where `previous_seal` is the previous entry's seal as **32 raw bytes**
   (for the first entry, 32 zero bytes).

Each entry's `previous_seal` must equal the previous entry's `seal`, and its
own `seal` must equal what you computed.

## 3. A script that does it

Save the record response as `record.json` and run this. It needs nothing
except Python 3. It works on the export's rows too: they carry their own
`deal_memo_id`, and their times are in the seal's spelling.

```python
import hashlib
import json

record = json.load(open("record.json", encoding="utf-8"))
# From the record endpoint: record["entries"]. From an export file: the rows
# of data["deal_record"] that share one deal_memo_id.
entries = record["entries"]

previous = "00" * 32
for entry in sorted(entries, key=lambda e: e["sequence"]):
    body = {
        "deal_memo_id": entry.get("deal_memo_id") or record["deal_memo_id"],
        "sequence": entry["sequence"],
        "kind": entry["kind"],
        "actor_role": entry["actor_role"],
        "actor_account_sha256": entry["actor_account_sha256"],
        "occurred_at": entry["occurred_at"],
        "recorded_at": entry["recorded_at"],
        "facts": entry["facts"],
    }
    canonical = json.dumps(
        body, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    seal = hashlib.sha256(
        b"deal-record/v1\n" + bytes.fromhex(previous) + canonical
    ).hexdigest()
    if entry["previous_seal"] != previous or entry["seal"] != seal:
        raise SystemExit(f"Entry {entry['sequence']} does not match.")
    previous = seal

print("Every seal matches. Latest seal:", previous)
```

The same check runs in our test suite, against real deals, on every change
(`test_the_seals_check_out_from_the_json_alone`).

## 4. What the seals prove, and what they do not

**They prove** the record has not changed since you last saw it, *if* you
kept the `latest_seal` you saw then. Recompute, and compare the seal at that
same entry with the one you kept.

**Our `intact` alone cannot prove** that we did not rebuild the whole record
and seal it again. Two things can: a seal you saved yourself, or the daily
outside timestamps in section 7, which do not depend on anyone having saved
anything. Within the same day, before that day's timestamp exists, only a
saved seal can. We say so because it is true.

## 5. Reading the facts

Figures appear as they are: amounts in paise, dates, statuses. **Anything a
person typed appears only as a SHA-256 fingerprint** (a field ending in
`_sha256`): the memo's terms, the proof link, notes and payment references.
To show that a fingerprint matches what you hold, hash your copy:

```python
import hashlib

hashlib.sha256("412345678901".encode("utf-8")).hexdigest()
```

`terms_sha256` covers the memo's terms, in this exact object, canonicalised
as in section 2. Which terms depends on the memo's `terms_version`, which
your export shows for each memo (D-127):

- **Version 1** (every memo made before 25 October 2026): `deliverables`,
  `fee_amount_paise`, `currency`, `cancellation_fee_paise`,
  `approval_window_days`, `payment_due_days`, `usage_rights_days`,
  `content_due_on` (as `YYYY-MM-DD`), `disclosure_required` and
  `extra_terms`. This never changes, so a version 1 seal verifies for ever.
- **Version 2**: the same fields, plus `deliverable_items`, the memo's list of
  deliverables in its agreed order, each line an object of exactly
  `platform`, `format`, `quantity` and `note` (`null` when there is none). An
  empty list is `[]`.
- **Version 3** (from 27 October 2026, D-140): version 2's fields, plus
  `draft_review`, `true` or `false`: whether a draft is shown and approved
  before the work is posted.

`actor_account_sha256` is the fingerprint of the acting account's id. Hash
your own account id the same way to find the entries you made. The other
side's account id is not shown to you, and it cannot be worked out from its
fingerprint.

## 6. Using it as evidence

Section 63 of the Bharatiya Sakshya Adhiniyam, 2023 asks for the hash value
of an electronic record produced in evidence, with the algorithm used. The
record gives you SHA-256 values for every step. **Whether that is enough in a
particular case is a legal question** for your lawyer; we do not claim it is.

## 7. Checking a day's outside timestamp

Every night, just after midnight in Tamil Nadu, one fingerprint (a Merkle
root) is computed over the latest seal of every deal on the platform, and
two independent timestamp authorities, **DigiCert** and **Sectigo**, sign a
statement that this fingerprint existed at that moment (D-060). They never
see any deal: only the fingerprint.

`GET /api/v1/deal-memos/{memo_id}/record/proof` (add `?date=YYYY-MM-DD` for
a particular day) gives you, for your deal:

- `seal`: your deal's latest seal at that day's cut-off;
- `leaf_index`, `leaf_count` and `audit_path`: how that seal joins the tree;
- `merkle_root`: the day's fingerprint;
- `timestamps`: each authority's signed token, in base64, exactly as issued.

Checking it takes two steps, and neither needs our code.

**Step 1: your seal is in the day's fingerprint.** The tree follows RFC 6962,
the standard behind Certificate Transparency. Save the proof as `proof.json`
and run:

```python
import base64
import hashlib
import json
import uuid

proof = json.load(open("proof.json", encoding="utf-8"))


def node(left, right):
    return hashlib.sha256(b"\x01" + left + right).digest()


leaf = uuid.UUID(proof["deal_memo_id"]).bytes + bytes.fromhex(proof["seal"])
result = hashlib.sha256(b"\x00" + leaf).digest()
index, last = proof["leaf_index"], proof["leaf_count"] - 1
for sibling in (bytes.fromhex(h) for h in proof["audit_path"]):
    if index % 2 == 1 or index == last:
        result = node(sibling, result)
        while index % 2 == 0 and index != 0:
            index, last = index >> 1, last >> 1
    else:
        result = node(result, sibling)
    index, last = index >> 1, last >> 1
if last != 0 or result.hex() != proof["merkle_root"]:
    raise SystemExit("The seal does not lead to that day's fingerprint.")
open("root.bin", "wb").write(result)
for stamp in proof["timestamps"]:
    open(stamp["authority"] + ".tsr", "wb").write(base64.b64decode(stamp["token_base64"]))
print("Your seal is in the day's fingerprint:", result.hex())
```

**Step 2: an outside authority signed that fingerprint, on that day.** With
OpenSSL, which most computers already have, and any standard root
certificate bundle (for example the one from `certifi`, or your system's):

```
openssl ts -verify -in digicert.tsr -data root.bin -CAfile cacert.pem
openssl ts -verify -in sectigo.tsr -data root.bin -CAfile cacert.pem
```

Each should end with `Verification: OK`. `openssl ts -reply -in digicert.tsr
-token_in -text` shows the time the authority signed it.

If `stamped` is `false`, neither authority has signed that day's root yet,
usually because they could not be reached; the service keeps trying for a
week. A missing day is shown, never hidden; a stamp got late carries the
true, later time it was signed, never the day's own.
The time on your proof is always the authority's own signed time, never
ours. A stamp whose signed time is more than 5 minutes from our clock
(`MAX_CLOCK_SKEW`) is kept only when the other authority's time agrees with
it: two outside clocks agreeing mean ours is wrong, and the founders are told
(`clock.ours_off`). Alone, or disagreeing with both, it is refused (D-217).

If the proof endpoint answers **409**, the record as it stands today no
longer leads to a root the authorities signed. That is what a rewritten or
backdated entry looks like, and it is the reason this section exists.

**We look for it too, every day.** Each nightly run recomputes the last
seven days' fingerprints from the record, compares each with the stored one,
and checks, offline, that every stamp kept for that day still signs it, as a
Certificate Transparency monitor checks a log against its signed tree heads
(RFC 9162 section 8.2). The stamps matter: whoever could rewrite the record
past its append-only guard could rewrite our stored fingerprint to match, but
not a signature an outside authority made. Today's day is handled first, so
a run cut short never costs today's stamp. These raise an error to the
founders (`anchor_service.py`): a rewrite (once a run, naming the oldest day
it shows in), today with no stamp at all, a day the run never reached, and a
gap that can no longer be filled. So a rewrite is found by us within a day,
not only when you ask.

## 8. How this compares with Certificate Transparency, and its gaps

| Certificate Transparency (RFC 9162) | Ours | Where we stand |
|---|---|---|
| A Merkle tree with RFC 6962's leaf and node prefixes | The same tree and prefixes | Meets |
| Inclusion proofs anyone can check | `record/proof`, checked by the script above with Python alone | Meets |
| Signed tree heads, signed by the log | Each day's root signed by two outside authorities (RFC 3161) rather than by us, so our own key is never what you trust | Goes further: no key of ours to steal or misuse |
| Monitors that re-check the log against its signed tree heads | Our nightly re-check of the last seven days: the record against each day's fingerprint, and each kept stamp against it (above) | Meets for seven days. Days older than that are checked only when someone asks for a proof |
| Consistency proofs between two tree sizes | None. Our tree is rebuilt each day over each deal's latest seal, not appended to, so one day's tree is not an extension of the last | **Falls short.** A party proves their own deal with a saved seal or a day's proof; nobody can prove the whole platform's history in one step |
| Several independent logs and gossip between watchers | Two independent timestamp authorities; no outside watcher reads our roots | **Falls short.** Publishing each day's root where others keep a copy would close it |

**Which of the twelve dimensions apply** (`CLAUDE.md` section 5): security, trust and safety, reliability and privacy most; they are what this page proves. Performance: the nightly run rebuilds up to eight days' trees, so its cost grows with the number of deals; it has **not been measured** yet, at any scale, and is owed in `docs/PERFORMANCE.md`. Design and business: none beyond showing the proof. **Not yet done:** a second person checking this page's scripts by hand on a real deal.
