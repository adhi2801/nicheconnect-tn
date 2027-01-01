"""Domain errors for payment records."""

from http import HTTPStatus

from app.core.errors import DomainError


class PaymentRecordExists(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "payment_record_exists"
    title = "This deal memo already has a payment record"


class PaymentRecordNotFound(DomainError):
    status_code = HTTPStatus.NOT_FOUND
    code = "payment_record_not_found"
    title = "No payment record for this deal memo"


class PaymentAlreadyMarkedPaid(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "payment_already_marked_paid"
    title = "This payment is already marked as sent"


class PaymentAlreadyConfirmed(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "payment_already_confirmed"
    title = "This payment is already confirmed as received"


class PaymentNotMarkedPaid(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "payment_not_marked_paid"
    title = "The brand has not marked this payment as sent yet"


class PaymentNotConfirmed(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "payment_not_confirmed"
    title = "This payment is not confirmed, so there is nothing to take back"


class ConfirmationIsFinal(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "payment_confirmation_final"
    title = "A confirmation can be taken back once, within 24 hours of making it"


class LessThanAgreedOnly(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "not_less_than_agreed"
    title = "That is not less than the agreed amount; confirm the payment instead"


class NothingToAnswer(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "nothing_to_answer"
    title = "The creator says nothing about this payment that you have not answered"


class UnknownPaymentMethod(DomainError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "unknown_payment_method"
    title = "That is not a payment method we record"


class InvalidPaymentReference(DomainError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_payment_reference"
    title = "That payment reference does not look usable"


class BarterMemoHasNoPayment(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "barter_memo_has_no_payment"
    title = "A barter deal has no payment to record"


class NotAPaymentParty(DomainError):
    status_code = HTTPStatus.FORBIDDEN
    code = "not_a_payment_party"
    title = "Only brand and creator accounts have payments"


class ReferenceAlreadyUsed(DomainError):
    # Asked once, never refused for good (D-260).
    status_code = HTTPStatus.CONFLICT
    code = "reference_already_used"
    title = "You have given this UPI reference before; check it, then send it again"


class CorrectionChangesNothing(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "correction_changes_nothing"
    title = "That is what it says already"


class NoCorrectionsLeft(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "no_corrections_left"
    title = "This payment's reference has been corrected as often as it can be"


class NoRestToCorrect(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "no_rest_to_correct"
    title = "No reference was given for the rest of this payment"


class SameAsAnEarlierPayment(DomainError):
    # A second payment always has a reference of its own (item 160).
    status_code = HTTPStatus.CONFLICT
    code = "same_as_an_earlier_payment"
    title = (
        "You gave that reference for this deal before; a second payment has its own. "
        "Give only the bank's reference, without an account number"
    )


class CheckWhereToPay(DomainError):
    # Asked, never refused for good: a wrong UPI ID is an honest reason to fail.
    status_code = HTTPStatus.CONFLICT
    code = "check_where_to_pay"
    title = (
        "There is no UPI ID here from when you first paid; check where to pay with "
        "the creator, on a contact you already had"
    )


class BankCannotSay(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "bank_cannot_say"
    title = "A bank can only say this of a UPI or bank payment, not of cash"


class NotSentAgain(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "not_sent_again"
    title = "The brand never said it sent this money again, so it cannot have come twice"


class NoAnswersLeft(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "no_answers_left"
    title = "You have answered this as often as you can; the deal's record keeps it all"


class ClaimChanged(DomainError):
    # The creator said another amount while the brand was answering this one.
    status_code = HTTPStatus.CONFLICT
    code = "claim_changed"
    title = "The creator has since said another amount; read it, then answer"


# --- paying by UPI (D-085) ------------------------------------------------------------


class UpiNotOpenYet(DomainError):
    # The notice a creator must read first comes from the validation pack
    # (constraint 6). Until it exists, nobody can give a UPI ID.
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "upi_not_open_yet"
    title = "Adding a UPI ID is not open yet"


class UpiNoticeChanged(DomainError):
    status_code = HTTPStatus.CONFLICT
    code = "upi_notice_changed"
    title = "The notice has changed since you read it; read the new one and try again"


class UpiChangeAlreadyInEffect(DomainError):
    # The 24 hours are over, so brands already see it: cancelling now would
    # not undo anything. Setting the earlier ID again is how to go back.
    status_code = HTTPStatus.CONFLICT
    code = "upi_change_already_in_effect"
    title = "That UPI ID is already in effect; set the one you want instead"
