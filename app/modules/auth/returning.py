"""When a sign-in may be a new holder of the number, not the account's owner (AU1).

A phone code proves who holds the number today. After a long gap that may be
someone else: a number cut off for non-use is given to a new person. Such a
sign-in starts **untrusted**, and `returning_routes.py` says what it may do.

This module is the rule alone: facts in, a decision out, nothing read and
nothing written, so every case can be tried. It decides nothing about people
already signed in: only a new sign-in can start untrusted.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

# From this long after the last trusted code login, a code alone is not
# enough (AU1 decision 1, option A).
CODE_GAP_LIMIT = timedelta(days=30)
# From this long, someone else may lawfully hold the number: operators may
# give out a number again 90 days after cutting it off.
REISSUE_AFTER = timedelta(days=90)


class ReturnTrigger(StrEnum):
    """Why a sign-in starts untrusted."""

    # A phone code, long after the last one, with no pass for this account.
    CODE_GAP = "code_gap"
    # The number's other side was away that long when this side was made.
    SECOND_SIDE = "second_side"
    # A passkey reset waits or took effect, and no passkey proved this login.
    PASSKEY_RESET = "passkey_reset"


class ReturnBand(StrEnum):
    """How likely a stranger is, from the gap alone, whatever the trigger."""

    # Away long enough that the number may lawfully be someone else's.
    # Nothing opens by waiting.
    STRANGER_POSSIBLE = "stranger_possible"
    # Not that long: a stranger would hold the number unlawfully.
    STRANGER_UNLAWFUL = "stranger_unlawful"


@dataclass(frozen=True)
class SignIn:
    """What is known about a sign-in to an account that already exists."""

    now: datetime
    # A passkey proved it, one not made during an open return.
    by_passkey: bool
    # The account's last trusted code login; when none was recorded, when the
    # account was made.
    last_code_login_at: datetime
    # The app showed a pass for this account that still holds.
    has_account_pass: bool
    # A passkey reset waits, or took effect and nobody has confirmed since.
    passkey_reset_open: bool = False
    # A new side was made on the number while this one was past the limit, and
    # this side has had no trusted code login since.
    second_side_made: bool = False


@dataclass(frozen=True)
class Untrusted:
    trigger: ReturnTrigger
    band: ReturnBand


def band_of(gap: timedelta) -> ReturnBand:
    """The band for a gap between code logins."""
    if gap >= REISSUE_AFTER:
        return ReturnBand.STRANGER_POSSIBLE
    return ReturnBand.STRANGER_UNLAWFUL


def judge(sign_in: SignIn) -> Untrusted | None:
    """Why this sign-in starts untrusted, or None when it is trusted.

    The order matters when several reasons hold. A reset can be cancelled,
    which frees the sign-ins it limited; the gap cannot. So the gap is named
    first: a sign-in with both reasons stays limited after a cancelled reset.
    """
    if sign_in.by_passkey:
        return None
    gap = sign_in.now - sign_in.last_code_login_at
    if gap > CODE_GAP_LIMIT and not sign_in.has_account_pass:
        return Untrusted(ReturnTrigger.CODE_GAP, band_of(gap))
    if sign_in.second_side_made:
        return Untrusted(ReturnTrigger.SECOND_SIDE, band_of(gap))
    if sign_in.passkey_reset_open:
        return Untrusted(ReturnTrigger.PASSKEY_RESET, band_of(gap))
    return None
