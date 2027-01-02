"""Domain errors for the deal memo module."""

from http import HTTPStatus
from typing import ClassVar

from app.core.errors import DomainError


class MemoNotFound(DomainError):
    # Also used for someone else's memo: 404, never 403, so its existence is
    # not confirmed (security.md section 2).
    status_code = HTTPStatus.NOT_FOUND
    code = "memo_not_found"
    title = "That deal memo does not exist"


class ApplicationNotAccepted(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "application_not_accepted"
    title = "Accept the application before writing a deal memo"


class CreatorLeft(DomainError):
    # The creator deleted their account (D-122): nothing new starts with
    # someone who left, though deals already agreed stay on the record.
    status_code = HTTPStatus.CONFLICT
    code = "creator_left"
    title = "This creator has left the platform"


class MemoAlreadyExists(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "memo_already_exists"
    title = "This application already has a deal memo"


class MemoStatusConflict(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "memo_status_conflict"
    title = "This memo is not in a state where that is allowed"


class ProofAwaitingAnswer(DomainError):
    # Proof is evidence of posted work: a brand answers it, by approving or
    # asking for a fix, before it may end the deal (D-147).
    status_code = HTTPStatus.CONFLICT
    code = "proof_awaiting_answer"
    title = "Approve the proof or ask for a fix before cancelling"


class FixAwaited(DomainError):
    # Work asked for again, by the brand or sent back by us because nobody could
    # open it, is given time to come: or asking for a fix and then
    # ending the deal would be a way never to pay for posted work (D-252).
    status_code = HTTPStatus.CONFLICT
    code = "fix_awaited"
    title = "Give the creator time to send the work again"


class CancellationCounts(DomainError):
    # Asked, never refused for good: nobody is marked without being told first.
    status_code = HTTPStatus.CONFLICT
    code = "cancellation_counts"
    title = (
        "The creator has started work, so cancelling will be counted on your brand's "
        "record. To cancel all the same, send it again with `count_understood`"
    )


class MemoNotEditable(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "memo_not_editable"
    title = "A memo can only be changed while it is a draft or a change was requested"


class BarterMemoHasNoFee(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "barter_memo_has_no_fee"
    title = "A barter campaign pays in goods, so its memo has no fee"


class PaidMemoNeedsFee(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "paid_memo_needs_fee"
    title = "This campaign type needs a fee in the memo"


class ProofNotFound(DomainError):
    status_code = HTTPStatus.NOT_FOUND
    code = "proof_not_found"
    title = "That proof submission does not exist"


class ProofAlreadyDecided(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "proof_already_decided"
    title = "This proof has already been reviewed"


class RevisionAlreadyUsed(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "revision_already_used"
    title = (
        "The agreed review time is over and you have already asked for one more change"
    )


class ProofNotSubmitted(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "proof_not_submitted"
    title = "There is no proof waiting for review"


class MemoNeedsDueDate(DomainError):
    # Without an agreed date nothing can ever be late, so a creator who never
    # delivers would never show on their delivery record (D-038 point a).
    status_code = HTTPStatus.CONFLICT
    code = "memo_needs_due_date"
    title = "Set the date the work is due before sending this memo"


class DueDateHasPassed(DomainError):
    # A date already behind us is not a date anybody can agree to: accepting
    # it would make the creator overdue on the day they said yes.
    status_code = HTTPStatus.CONFLICT
    code = "due_date_has_passed"
    title = "The agreed due date has already passed. Set a new one first"


class DueDateTooFar(DomainError):
    """A due date more than a year ahead: almost certainly a mistyped year,
    refused as a campaign's closing date (C11) and availability (C9) refuse
    one. Unbounded, a date at the end of the calendar broke every read that
    moves it by the days a brand held a draft, the creator's delivery record
    among them, and the deal's calendar file (audit C13)."""

    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "validation_failed"
    title = "Some fields are missing or invalid"

    def __init__(self) -> None:
        super().__init__()
        self.errors = [
            {
                "field": "content_due_on",
                "message": "Choose a due date within a year from today; check the year",
            }
        ]


class CheckpointNotFound(DomainError):
    # No checkpoint covers this deal yet (its first entry is newer than the
    # last one), or none exists for the date asked about.
    status_code = HTTPStatus.NOT_FOUND
    code = "checkpoint_not_found"
    title = "No daily checkpoint covers this deal for that date yet"


class RecordDoesNotMatchCheckpoint(DomainError):
    # The record, recomputed today, no longer leads to a root the authorities
    # stamped. That is what a rewrite or a backdated entry looks like, so it is
    # answered plainly rather than as a server error (D-060).
    status_code = HTTPStatus.CONFLICT
    code = "record_does_not_match_checkpoint"
    title = "The deal record no longer matches its stamped daily checkpoint"


# --- proof files (D-065) --------------------------------------------------------


class TooManyPendingUploads(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "too_many_pending_uploads"
    title = "Finish or submit the uploads already started before starting more"


class ProofFileNotFound(DomainError):
    # Someone else's file, a file on another deal, or one already used: all
    # the same answer, so nothing about other files is confirmed.
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "proof_file_not_found"
    title = "A file in this proof is not one of your uploads for this deal"


class ProofFileNotUploaded(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "proof_file_not_uploaded"
    title = "A file in this proof has not finished uploading"


class ProofNeedsEvidence(DomainError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "proof_needs_evidence"
    title = "A proof needs a link to the post, at least one file, or both"


class ProofAlreadyUsed(DomainError):
    # Asked once, never refused for good (D-267).
    status_code = HTTPStatus.CONFLICT
    code = "proof_already_used"
    title = "You gave this as proof on another deal; check it, then send it again"


class ProofReadingNotFound(DomainError):
    # A file not on this proof gets the same answer: nothing about other
    # deals' files is confirmed.
    status_code = HTTPStatus.NOT_FOUND
    code = "proof_reading_not_found"
    title = "That file on this proof has not been read"


class ProofReadingNotMarkable(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "proof_reading_not_markable"
    title = "Only numbers that were read from the screenshot can be marked as misread"


class ProofReadingAlreadyMarked(DomainError):
    # Once: the mark sits next to the reading for good, so the brand never
    # sees a note that changes after they read it.
    status_code = HTTPStatus.CONFLICT
    code = "proof_reading_already_marked"
    title = "This reading has already been marked as misread"


class NotesClosed(DomainError):
    # Notes run from the memo being sent until the deal ends (D-128).
    status_code = HTTPStatus.CONFLICT
    code = "notes_closed"
    title = "Notes can be written once the memo is sent, until the deal ends"


class ShipmentClosed(DomainError):
    # Goods are sent on an agreed barter deal only (D-131).
    status_code = HTTPStatus.CONFLICT
    code = "shipment_closed"
    title = "A shipment is recorded on an agreed barter deal only"


class ShipmentAlreadyReceived(DomainError):
    # Once the creator says it arrived, neither side changes the shipment.
    status_code = HTTPStatus.CONFLICT
    code = "shipment_already_received"
    title = "The creator has already said this shipment arrived"


class ShipmentNotFound(DomainError):
    status_code = HTTPStatus.NOT_FOUND
    code = "shipment_not_found"
    title = "No shipment has been recorded on this deal yet"


class FeedbackClosed(DomainError):
    # Feedback runs from a deal finishing for 14 days, once a side (D-136).
    status_code = HTTPStatus.CONFLICT
    code = "feedback_closed"
    title = "Feedback can't be given on this deal now"

    REASONS: ClassVar[dict[str, str]] = {
        "not_finished": "The deal has not finished: feedback opens once it is paid and confirmed, or its barter work approved.",
        "already_given": "You have already given feedback on this deal; it can't be changed.",
        "closed": "The 14 days for feedback on this deal have passed.",
    }

    @classmethod
    def because(cls, reason: str) -> FeedbackClosed:
        return cls(cls.REASONS[reason])


# Drafts shown before posting (item 27, D-140).
class DraftNotFound(DomainError):
    status_code = HTTPStatus.NOT_FOUND
    code = "draft_not_found"
    title = "That draft does not exist"


class DraftAlreadyDecided(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "draft_already_decided"
    title = "This draft has already been answered"


class DraftImagesNotReady(DomainError):
    # Nothing is approved that the brand could not yet open (item 27, piece 2).
    status_code = HTTPStatus.CONFLICT
    code = "draft_images_not_ready"
    title = "This draft's images are still being cleaned; try again in a minute"


class DraftReviewNotAgreed(DomainError):
    # The memo's agreed terms decide it; it cannot be switched on mid-deal.
    status_code = HTTPStatus.CONFLICT
    code = "draft_review_not_agreed"
    title = "This deal's terms do not include a draft review"


class DraftReviewNeedsNewTerms(DomainError):
    # A memo sealed with terms version 1 or 2 never covers the draft review.
    status_code = HTTPStatus.CONFLICT
    code = "draft_review_needs_new_terms"
    title = "This memo was made before draft reviews; draft a new memo to add one"


class DraftNotApproved(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "draft_not_approved"
    title = "Show the brand a draft and have it approved before submitting proof"


# --- direct offers (D-189) ----------------------------------------------------


class DirectOffersOff(DomainError):
    # Off until the validation pack gives the link page's and the code
    # message's notice wording (constraint 6), and `DIRECT_OFFERS_ENABLED`.
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "direct_offers_unavailable"
    title = "Direct offers are not available yet"


class DirectOfferNotFound(DomainError):
    # An unknown link, someone else's offer, or an offer from a creator who
    # is suspended or left: all alike, so nothing is confirmed to exist.
    status_code = HTTPStatus.NOT_FOUND
    code = "direct_offer_not_found"
    title = "That offer does not exist"


class DirectOfferExpired(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_expired"
    title = "This offer's 14 days have run out. Ask the creator to send it again"


class DirectOfferWithdrawn(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_withdrawn"
    title = "The creator withdrew this offer"


class DirectOfferStopped(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_stopped"
    title = "This number asked to receive no more offers from this creator"


class DirectOfferAlreadyAccepted(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_already_accepted"
    title = "This offer has already been accepted. Sign in to see the deal"


class DirectOfferTermsMismatch(DomainError):
    # The brand accepts the exact terms it was shown (their fingerprint), or
    # none: the creator cannot change an offer, only withdraw it.
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_terms_mismatch"
    title = "These are not the terms of this offer. Open the link again"


class DirectOfferDailyLimit(DomainError):
    # A Tamil Nadu day's ceiling, counted in the database (D-189).
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "direct_offer_daily_limit"
    title = "You have sent 10 direct offers today. Try again tomorrow"


class DirectOfferNumberLimit(DomainError):
    # Any 7 days' ceiling on one number, from everyone (D-189).
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "direct_offer_number_limit"
    title = "This number has received 10 direct offers this week. Try again later"


class DirectOfferCreatorNumberLimit(DomainError):
    # Any 7 days' ceiling from one creator to one number (D-189).
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "direct_offer_creator_number_limit"
    title = "You have sent this number 3 direct offers this week. Try again later"


class DirectOfferCodesUsedUp(DomainError):
    # An offer's codes for its whole life (D-235, the outsider review's DM1):
    # 3, however many days it waits, so a link cannot be used to message its
    # number again and again. Not a 429: waiting never frees one.
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_codes_used_up"
    title = "This offer has had all its codes. Ask whoever sent it to send it again"


class DirectOfferCodeDailyLimit(DomainError):
    # A Tamil Nadu day's codes from one creator's offers, across every number
    # (D-235): 10. Said of the offer, never the creator's count or numbers.
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "direct_offer_code_daily_limit"
    title = "No more codes can be sent for this offer today. Try again tomorrow"


class DirectOfferStoppedByRecipient(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_stopped_by_recipient"
    title = "This number asked to receive no more offers from you"


class DirectOfferOwnNumber(DomainError):
    # One person's two sides never deal with each other (D-126).
    status_code = HTTPStatus.CONFLICT
    code = "direct_offer_own_number"
    title = "That is your own number. Send the offer to the brand's"


class BrandAccountExists(DomainError):
    # Said only after the number's own code was right, so only its holder
    # learns that the number has a brand account.
    status_code = HTTPStatus.CONFLICT
    code = "brand_account_exists"
    title = "This number already has a brand account, so it cannot accept a direct offer"
