"""Request and response shapes for payment records."""

import uuid
from dataclasses import asdict
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.core.literals import ensure_same_values
from app.core.taxonomy import CURRENCY
from app.modules.payment_status.correction_models import (
    PARTS,
    PaymentReferenceCorrection,
)
from app.modules.payment_status.listing import VIEWS, Bucket, PaymentRow, PaymentTotals
from app.modules.payment_status.models import (
    BRAND_ANSWERS,
    PAYMENT_METHODS,
    REFERENCE_MAX_LENGTH,
    SENT_REST,
    PaymentStatus,
)
from app.modules.payment_status.reliability import (
    HAS_HISTORY,
    NO_HISTORY_YET,
    ReliabilityRecord,
)
from app.modules.payment_status.same_reference import ALSO_FOR, SameReference
from app.modules.payment_status.sent_again_models import (
    ANSWERS,
    EARLIER_PAYMENT,
    PaymentSentAgain,
)
from app.modules.payment_status.service import (
    MAX_BULK_MARK_PAID,
    PAYMENT_STATES,
    REFERENCE_MIN_LENGTH,
    days_overdue,
    derive_state,
    is_auto_matchable,
)
from app.modules.profiles.brand_domain_models import BrandDomain
from app.modules.profiles.brand_names import NameFlag
from app.modules.profiles.schemas import (
    BrandNameFlagRead,
    VerifiedDomainRead,
    to_brand_name_flag_read,
    to_verified_domain_read,
)

# The most a JSON number holds exactly; the agreed amount is the real ceiling.
MAX_AMOUNT_PAISE = 2**53 - 1

PaymentMethod = Literal["upi", "bank_transfer", "cash"]
BrandAnswer = Literal["sent_rest", "paid_in_full"]
PaymentState = Literal[
    "due",
    "late",
    "unpaid",
    "paid",
    "unconfirmed",
    "not_received",
    "received_less",
    "confirmed",
]

ReferencePart = Literal["payment", "rest"]
EarlierPayment = Literal["came_back", "unsettled"]
SentAgainAnswer = Literal["sent_again", "bank_says_arrived"]
AlsoFor = Literal["another_creator", "this_payment", "your_other_deals"]

# Keeps these lists honest against the database's own allow-lists.
ensure_same_values("PaymentMethod", PaymentMethod, PAYMENT_METHODS)
ensure_same_values("PaymentState", PaymentState, PAYMENT_STATES)
ensure_same_values("BrandAnswer", BrandAnswer, BRAND_ANSWERS)
ensure_same_values("AlsoFor", AlsoFor, ALSO_FOR)
ensure_same_values("ReferencePart", ReferencePart, PARTS)
ensure_same_values("EarlierPayment", EarlierPayment, EARLIER_PAYMENT)
ensure_same_values("SentAgainAnswer", SentAgainAnswer, ANSWERS)

_CHECKED = (
    "True once the brand has checked a UPI reference it was asked about "
    "(`reference_already_used`). Ask the person; never send it unasked"
)


class MarkPaidRequest(BaseModel):
    """What the brand says when it has sent the money."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    method: Annotated[
        PaymentMethod,
        Field(description="How the money was sent"),
    ]
    reference: Annotated[
        str,
        Field(
            min_length=REFERENCE_MIN_LENGTH,
            max_length=REFERENCE_MAX_LENGTH,
            description=(
                "The UPI reference number, the bank UTR, or a note saying how "
                "cash was handed over. A UPI reference is 12 digits, a NEFT "
                "UTR 16 characters, an RTGS UTR 22."
            ),
            examples=["412345678901"],
        ),
    ]
    reference_checked: bool = Field(default=False, description=_CHECKED)


class CorrectReferenceRequest(MarkPaidRequest):
    """What a mistyped reference should have said."""

    part: ReferencePart = Field(
        description="The reference given when it was marked sent, or the rest's"
    )


class SentAgainRequest(MarkPaidRequest):
    """A second payment, after the creator says the first never came."""

    earlier_payment: EarlierPayment = Field(
        description=(
            "What the brand's own bank or UPI app says of the payment before: "
            "`came_back` (failed or refunded), or `unsettled` (pending or not clear). "
            "An unsettled one can still arrive, so the creator looks for both"
        )
    )
    details_checked: bool = Field(
        default=False,
        description=(
            "True once the brand has checked a changed UPI ID with the creator, on a "
            "contact it already had (`check_where_to_pay`). Ask the person; never "
            "send it unasked"
        ),
    )


class ReceivedLessRequest(BaseModel):
    """How much the creator says has arrived."""

    model_config = ConfigDict(extra="forbid")

    amount_paise: int = Field(
        gt=0,
        le=MAX_AMOUNT_PAISE,
        description=(
            "All that has arrived so far, in paise; below the agreed amount. Say "
            "`not-received` when nothing has"
        ),
        examples=[700000],
    )


class AnswerLessRequest(BaseModel):
    """The brand's answer to a creator who says less arrived."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer: BrandAnswer
    received_less_paise: int = Field(
        gt=0,
        le=MAX_AMOUNT_PAISE,
        description=(
            "The amount being answered, as the payment showed it. Refused if the "
            "creator has said another since"
        ),
    )
    method: PaymentMethod | None = Field(
        default=None, description="How the rest was sent; with `sent_rest` only"
    )
    reference: str | None = Field(
        default=None,
        min_length=REFERENCE_MIN_LENGTH,
        max_length=REFERENCE_MAX_LENGTH,
        description="What identifies the rest; with `sent_rest` only",
    )
    reference_checked: bool = Field(default=False, description=_CHECKED)

    @model_validator(mode="after")
    def the_rest_says_how(self) -> AnswerLessRequest:
        given = (self.method is not None, self.reference is not None)
        if given != ((self.answer == SENT_REST),) * 2:
            raise PydanticCustomError(
                "rest_needs_method_and_reference",
                "Give the method and reference with sent_rest, and with nothing else",
            )
        return self


class SameReferenceRead(BaseModel):
    """What else the brand gave this payment's UPI reference for.

    `another_creator`: say "This brand gave the same reference for another
    payment. Check your bank app before you confirm", and nothing about whose.
    `this_payment`: the rest was given the first payment's reference; say the
    same. `your_other_deals`: one payment covers this many of this creator's
    deals, for `amount_paise` in all.
    """

    model_config = ConfigDict(from_attributes=True)

    also_for: AlsoFor
    deals: int = Field(
        description="This creator's own deals with that reference, this one included"
    )
    amount_paise: int = Field(description="What those deals agreed, in all")


class CorrectionRead(BaseModel):
    """What a reference said before the brand corrected it (D-261)."""

    model_config = ConfigDict(from_attributes=True)

    number: int
    part: ReferencePart
    previous_method: PaymentMethod
    previous_reference: str
    corrected_at: datetime


class SentAgainRead(BaseModel):
    """What the brand answered when the creator said the payment never came.

    `sent_again`: show the amount, date and reference for the creator to ask
    their bank about; with `unsettled`, say both payments may arrive.
    `bank_says_arrived`: about the payment already recorded. Always what the
    brand says, never a finding.
    """

    model_config = ConfigDict(from_attributes=True)

    number: int
    answer: SentAgainAnswer
    method: PaymentMethod | None
    reference: str | None
    earlier_payment: EarlierPayment | None
    answered_at: datetime


class PaymentRead(BaseModel):
    """A payment record, with its state read from the dates.

    `state` is not a stored column. It is worked out from `due_on`,
    `marked_paid_at`, `confirmed_at`, `not_received_at` and `received_less_at`
    against today, so it can never be stale (see models.py). `not_received` and
    `received_less`: the brand says it paid, and the creator says it has not
    arrived, or that less came. Show each as what that side says, never as a
    finding about either.
    """

    id: uuid.UUID
    deal_memo_id: uuid.UUID
    amount_paise: int
    currency: str = CURRENCY
    due_on: date
    state: PaymentState
    days_overdue: int
    method: PaymentMethod | None
    reference: str | None
    # Whether this reference could ever be checked against a bank feed. Only
    # a real 12-digit UPI reference can (D-027).
    reference_auto_matchable: bool
    marked_paid_at: datetime | None
    confirmed_at: datetime | None
    not_received_at: datetime | None = Field(
        description="When the creator said it has not arrived; null once they confirm"
    )
    received_twice_at: datetime | None = Field(
        description=(
            "When the creator said both payments came. The two settle it directly; "
            "never ask a creator to return money because the brand says so"
        )
    )
    received_less_paise: int | None = Field(
        description="All the creator says has arrived, when less than agreed"
    )
    received_less_at: datetime | None
    brand_answer: BrandAnswer | None = Field(
        description=(
            "The brand's latest answer to that; `brand_has_answered` says whether it "
            "answers what the creator says now"
        )
    )
    brand_answered_at: datetime | None
    brand_has_answered: bool
    rest_method: PaymentMethod | None
    rest_reference: str | None
    same_reference: SameReferenceRead | None = Field(
        description=(
            "Set until the creator confirms, when the brand gave this UPI reference "
            "for something else too. A reason to look in the bank app, never a finding"
        )
    )
    corrections: list[CorrectionRead] = Field(
        description=(
            "What the brand's references said before each correction, oldest "
            "first; empty when never corrected. Only corrections: a new answer "
            "to 'less arrived' replaces the rest's reference and is not listed"
        )
    )
    sent_again: list[SentAgainRead] = Field(
        description=(
            "The brand's answers to 'it never came', oldest first, three at most. "
            "None of them settles the payment: only the creator's confirmation does"
        )
    )
    never_came_answered: bool = Field(
        description="Whether the last of them answers what the creator says now"
    )
    # One the creator raised holds the payment at `late` rather than letting it
    # harden into `unpaid` (D-027); one the brand raised does not (D-263).
    has_open_dispute: bool
    created_at: datetime
    updated_at: datetime


def to_read(
    payment: PaymentStatus,
    today: date,
    *,
    has_open_dispute: bool = False,
    creator_disputes: bool = False,
    same_reference: SameReference | None,
    corrections: list[PaymentReferenceCorrection],
    sent_again: list[PaymentSentAgain],
) -> PaymentRead:
    """Build the response, including the parts that are worked out."""
    return PaymentRead(
        id=payment.id,
        deal_memo_id=payment.deal_memo_id,
        amount_paise=payment.amount_paise,
        currency=payment.currency,
        due_on=payment.due_on,
        state=derive_state(payment, today, creator_disputes=creator_disputes),
        days_overdue=days_overdue(payment, today),
        method=payment.method,
        reference=payment.reference,
        reference_auto_matchable=is_auto_matchable(payment),
        marked_paid_at=payment.marked_paid_at,
        confirmed_at=payment.confirmed_at,
        not_received_at=payment.not_received_at,
        received_twice_at=payment.received_twice_at,
        received_less_paise=payment.received_less_paise,
        received_less_at=payment.received_less_at,
        brand_answer=payment.brand_answer,
        brand_answered_at=payment.brand_answered_at,
        brand_has_answered=payment.brand_has_answered,
        rest_method=payment.rest_method,
        rest_reference=payment.rest_reference,
        same_reference=SameReferenceRead.model_validate(same_reference)
        if same_reference
        else None,
        corrections=[CorrectionRead.model_validate(one) for one in corrections],
        sent_again=[SentAgainRead.model_validate(one) for one in sent_again],
        never_came_answered=(
            payment.not_received_at is not None
            and bool(sent_again)
            and sent_again[-1].answered_at >= payment.not_received_at
        ),
        has_open_dispute=has_open_dispute,
        created_at=payment.created_at,
        updated_at=payment.updated_at,
    )


ReliabilityStatus = Literal["new_brand_no_history_yet", "has_payment_history"]

ensure_same_values("ReliabilityStatus", ReliabilityStatus, (NO_HISTORY_YET, HAS_HISTORY))


class BrandCancellationsRead(BaseModel):
    """Deals the brand cancelled after the creator had started work (D-272).

    What happened, never why. Say all of it together: "cancelled after work had
    started: 2 of 15 deals, with 2 creators". It takes nothing from how the brand
    pays. Left out: a deal cancelled before any work, one whose work was approved,
    one where the creator sent nothing for more than 7 days after being asked for a
    change or after we sent back a file nobody could open, one the creator had left undelivered, and one whose creator could not
    have sent anything.
    """

    deals_cancelled: int
    deals_started: int = Field(
        description="Every deal whose creator had started work, however it ended"
    )
    distinct_creators: int = Field(
        description="How many different creators the cancelled deals were with"
    )
    barter_deals_cancelled: int = Field(
        description="Barter, shown apart and in none of the other three (D-026)"
    )


class BrandReliabilityRead(BaseModel):
    """How a brand pays, from what happened rather than from opinions.

    `paid_on_time_share` and `median_days_to_pay` are `null` until the brand
    has three completed deals (D-027). **Null means "not enough to say" and
    must never be shown as zero** — the two mean opposite things here.

    The figures also hold the unconfirmed deals the brand's owner agreed for a
    brand they have since handed over (D-250).

    A completed deal is one whose outcome somebody other than the brand
    settles (D-249): the creator confirmed it (`deals_paid`), it ran past its
    deadline unpaid (`deals_unpaid`), or the creator says it has not arrived
    (`deals_not_received`). One the brand marked sent after its due date also
    counts, as not on time, because the brand itself dates it late; so does one
    never marked sent, as old as an unpaid one and held short of `deals_unpaid`
    only by a dispute the creator has open.

    A payment the creator denied, and confirmed only more than three days after
    it was marked sent, is in `deals_paid` and is not on time.

    `deals_received_less` is every payment the creator says came to less than
    agreed (D-257). It is shown and marks nothing by itself, however many say
    it: tax held back or a bank's charge also makes less arrive. One the brand
    dated after its due date is late, as above. Three kinds are in `deals_paid`
    and left out of the share paid on time: one they said came to less, then
    confirmed in full more than three days after it was marked sent, and one
    whose confirmation was taken back and given again more than three days
    later, since nobody can state its day; and one whose rest was sent after the due
    date, which `deals_rest_sent_late` counts.

    `deals_paid_unconfirmed` is every payment only the brand says it sent,
    late or not. Show it, `deals_not_received`, `deals_received_less` and
    `currently_overdue` whatever the status.
    """

    brand_id: uuid.UUID
    status: ReliabilityStatus
    deals_completed: int
    deals_paid: int = Field(description="The creator confirmed the money arrived")
    deals_unpaid: int
    deals_not_received: int = Field(
        description=(
            "The brand says it paid; the creator says it has not arrived. What each "
            "side says, not a finding. Always reported"
        )
    )
    deals_received_less: int = Field(
        description=(
            "The brand says it paid; the creator says less than agreed arrived. What "
            "each side says, not a finding. Always reported"
        )
    )
    deals_rest_sent_late: int = Field(
        description=(
            "Paid in part on time, and the brand says it sent the rest after the due "
            "date. Neither on time nor late: left out of `paid_on_time_share`, unless "
            "the creator first said it never came. Always reported"
        )
    )
    deals_paid_unconfirmed: int = Field(
        description=(
            "The brand says it paid; the creator has not answered. Never counted as "
            "paid. One marked sent after its due date is also in `deals_completed`, "
            "as not on time. Always reported"
        )
    )
    currently_overdue: int
    paid_on_time_share: float | None
    median_days_to_pay: float | None
    distinct_creators: int = Field(
        description=(
            "How many different creators the settled deals were with. Show it beside "
            "the figures: many deals with one creator say less than the same number "
            "across many"
        )
    )
    mostly_very_small: bool | None = Field(
        description=(
            "More than half the settled deals were for under 1,000 rupees each. When "
            "true, say beside the figures that most of these deals were very small, "
            "and nothing more: it takes nothing from the deals never paid. No amount "
            "is ever given. A deal paid by commission is never called small, since "
            "we hold only its fixed part. Null below three completed deals of other kinds (D-268)"
        )
    )
    cancellations: BrandCancellationsRead | None = Field(
        default=None,
        description=(
            "Deals cancelled after work had started, always reported, whatever "
            "`status` says. Null while this is switched off: show nothing then, never "
            "that there were none"
        ),
    )
    verified_domain: VerifiedDomainRead | None = Field(
        default=None,
        description=(
            "The website domain the brand proved it controls, checked daily "
            "(item 74); null when it has none. A fact about the domain, not a "
            "verdict on the brand"
        ),
    )
    brand_name_flag: BrandNameFlagRead | None = Field(
        default=None,
        description=(
            "Set when the brand's name looks like another brand's whose domain "
            "it has not verified, or mixes look-alike letters (item 75). Show it "
            "beside the brand's name; null when there is nothing to say"
        ),
    )


def to_reliability_read(
    record: ReliabilityRecord,
    domain: BrandDomain | None = None,
    name_flag: NameFlag | None = None,
) -> BrandReliabilityRead:
    return BrandReliabilityRead(
        brand_id=record.brand_id,
        status=record.status,
        deals_completed=record.deals_completed,
        deals_paid=record.deals_paid,
        deals_unpaid=record.deals_unpaid,
        deals_not_received=record.deals_not_received,
        deals_received_less=record.deals_received_less,
        deals_rest_sent_late=record.deals_rest_sent_late,
        deals_paid_unconfirmed=record.deals_paid_unconfirmed,
        currently_overdue=record.currently_overdue,
        paid_on_time_share=record.paid_on_time_share,
        median_days_to_pay=record.median_days_to_pay,
        distinct_creators=record.distinct_creators,
        mostly_very_small=record.mostly_very_small,
        cancellations=None
        if record.cancellations is None
        else BrandCancellationsRead(**asdict(record.cancellations)),
        verified_domain=None if domain is None else to_verified_domain_read(domain),
        brand_name_flag=None if name_flag is None else to_brand_name_flag_read(name_flag),
    )


# --- many at once --------------------------------------------------------------


class BulkMarkPaidRow(MarkPaidRequest):
    """One row of a bank bulk transfer: which deal, how it was sent, its reference."""

    memo_id: uuid.UUID


class BulkMarkPaidRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payments: list[BulkMarkPaidRow] = Field(
        min_length=1,
        max_length=MAX_BULK_MARK_PAID,
        description=f"1 to {MAX_BULK_MARK_PAID} rows, each deal memo at most once",
    )

    @model_validator(mode="after")
    def each_deal_once(self) -> BulkMarkPaidRequest:
        # Two rows for one deal would make "which reference is the real one"
        # a question the order of the list answers. Refuse it instead.
        memo_ids = [row.memo_id for row in self.payments]
        if len(set(memo_ids)) != len(memo_ids):
            raise PydanticCustomError(
                "duplicate_memo", "Each deal memo can appear only once in a request"
            )
        return self


class RowProblem(BaseModel):
    """Why one row was refused, in the same terms a single request would get."""

    status: int
    code: str
    title: str
    detail: str | None = None


class BulkMarkPaidResult(BaseModel):
    index: int = Field(description="The row's position in the request, from 0")
    memo_id: uuid.UUID
    outcome: Literal["recorded", "refused"]
    payment: PaymentRead | None = Field(description="Set when recorded")
    problem: RowProblem | None = Field(description="Set when refused")


class BulkMarkPaidRead(BaseModel):
    """Every row's result, in the order the rows were sent."""

    recorded: int
    refused: int
    results: list[BulkMarkPaidResult]


# --- every payment across a party's deals (D-075) -----------------------------------------

PaymentView = Literal["to_pay", "awaiting_confirmation", "finished"]

ensure_same_values("PaymentView", PaymentView, VIEWS)


class PaymentListItem(PaymentRead):
    """A payment record plus the deal it belongs to, so a list needs no
    second call per row."""

    campaign_id: uuid.UUID
    campaign_title: str
    creator_id: uuid.UUID
    creator_handle: str
    creator_display_name: str
    brand_id: uuid.UUID
    brand_name: str


def to_list_item(
    row: PaymentRow,
    today: date,
    *,
    has_open_dispute: bool,
    creator_disputes: bool,
    same_reference: SameReference | None,
    corrections: list[PaymentReferenceCorrection],
    sent_again: list[PaymentSentAgain],
) -> PaymentListItem:
    return PaymentListItem(
        **to_read(
            row.payment,
            today,
            has_open_dispute=has_open_dispute,
            creator_disputes=creator_disputes,
            same_reference=same_reference,
            corrections=corrections,
            sent_again=sent_again,
        ).model_dump(),
        campaign_id=row.campaign_id,
        campaign_title=row.campaign_title,
        creator_id=row.creator_id,
        creator_handle=row.creator_handle,
        creator_display_name=row.creator_display_name,
        brand_id=row.brand_id,
        brand_name=row.brand_name,
    )


class PaymentBucketRead(BaseModel):
    count: int = Field(ge=0)
    amount_paise: int = Field(ge=0)
    currency: str = CURRENCY


class PaymentTotalsRead(BaseModel):
    """How many payments, and how much, in each view, as of `as_of`.

    `overdue` is the part of `to_pay` past its due date. It is always
    returned, zero included, so a screen can never hide it. `not_received` is
    the part of `awaiting_confirmation` the creator says has not arrived: the
    creator is not being waited on for it, the brand is. `received_less` is the
    part they say came to less; its amount is what was agreed.
    """

    as_of: date
    to_pay: PaymentBucketRead
    overdue: PaymentBucketRead
    awaiting_confirmation: PaymentBucketRead
    not_received: PaymentBucketRead
    received_less: PaymentBucketRead
    finished: PaymentBucketRead


def to_totals_read(totals: PaymentTotals, today: date) -> PaymentTotalsRead:
    def bucket(found: Bucket) -> PaymentBucketRead:
        return PaymentBucketRead(count=found.count, amount_paise=found.amount_paise)

    return PaymentTotalsRead(
        as_of=today,
        to_pay=bucket(totals.to_pay),
        overdue=bucket(totals.overdue),
        awaiting_confirmation=bucket(totals.awaiting_confirmation),
        not_received=bucket(totals.not_received),
        received_less=bucket(totals.received_less),
        finished=bucket(totals.finished),
    )
