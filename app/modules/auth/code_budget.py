"""The budget on login codes sent to phones, across everyone (D-227).

Every code costs money, and a flood of codes nobody answers lowers our
WhatsApp sender's quality rating until Meta restricts it, and then **nobody
can sign in** (outsider review S1). The per-phone caps in `service.py` and
the per-address limit in the router stop one number or one address; they do
nothing against a script that walks thousands of numbers from thousands of
addresses. This budget holds across all of them:

- **hourly and daily caps on every code sent** (`CODE_BUDGET_PER_HOUR`,
  `CODE_BUDGET_PER_DAY`), which bound what a flood can cost us;
- **per block of 10,000 neighbouring numbers** in any hour, since pumping
  walks a number range;
- **per IPv6 /64** in any hour. Jio gives each subscriber a /64, so the
  full address is no limit at all there; a site given a /56 holds 256 of
  them (RFC 6177), so this is a floor, not a wall. **IPv4 has no cap of its
  own here** (Adhi, 10 December 2026): Indian mobile networks put thousands
  of strangers behind one address (carrier-grade NAT), and a cap there
  would lock a whole venue out at a sign-up event (review AU5). The /64
  cap is inactive in production today: the load balancer answers IPv4
  only (`infra/modules/app/edge.tf`), so every caller arrives with an IPv4
  address. It starts working once the load balancer is made dual-stack, an
  infrastructure change proposed on its own.

**Who it never stops** (Adhi, 10 December 2026, after the review found one
person could lock everyone out, or one chosen person): a phone that signed
in before carries a pass (`known_device.py`) and skips these caps; and a
step-up code goes only to the signed-in person's own number, so it is not
counted here at all. Both keep the number's own caps.

**Guarded mode only alarms.** Once `GUARD_MIN_SENT` or more codes went out in
the last hour and under a quarter of them were used, the earliest sign of
pumping providers name (Stytch, Twilio), the founders are told. It refuses
nothing: a tighter cap there would let anyone stop every sign-in for the
price of 30 unanswered codes.

**Alarm only for now** (`CODE_BUDGET_REFUSES` false, Adhi, 11 December
2026): a cap reached alarms the founders once an hour and the code still
goes, counted; a Valkey out of reach lets it go too. Until the website keeps
the pass and admin login gives one, refusing would lock out everyone without
a pass, admins included. **With refusing on, it fails closed**: a spent cap,
or a Valkey that cannot be reached, is `CodesResting` (503 with
`Retry-After`), and no code is sent that the budget cannot count. A passkey
sign-in sends no code and is untouched.

Every check, count and alarm is one Lua script, so two requests can never
both pass the last place under a cap, and a refused code is counted
nowhere. Each counter is a sorted set of one member per code, scored by its
time in milliseconds: a sliding window, not a bucket that resets on the hour
and lets twice the cap through across it.

**Each alarm is logged at error level once an hour**, not once a request
(error tracking sends error lines to the founders, and a flood of them
would hide every other error); the refusals after it are info. No line
carries a number or an address.
"""

import ipaddress
import logging
import time
from dataclasses import dataclass
from datetime import datetime
from typing import cast

import redis

from app.core.config import settings
from app.core.redis_client import get_redis
from app.modules.auth.exceptions import CodesResting

logger = logging.getLogger(__name__)

# Guarded mode needs this many codes in the hour before it judges the share
# used: three unanswered codes at night are people, not an attack.
GUARD_MIN_SENT = 30

# The digits a block leaves off: the last four, so 10,000 numbers a block.
BLOCK_DIGITS = 4

IPV6_NETWORK_PREFIX = 64

# When Valkey cannot be reached: long enough not to hammer it, short enough
# that a person retrying soon after it is back gets their code.
UNREACHABLE_RETRY_SECONDS = 60

# Every key starts with this; tests give each test a prefix of its own, so
# the suite, which shares one Valkey, never shares a count.
KEY_PREFIX = "code-budget"

# KEYS: sent, used, block, network, then the alarm keys: guarded, day, hour,
#       block, network (one per scope, never one per block or network, so
#       nobody can make the founders' alarm sound more than once an hour).
# ARGV: now_ms, member, per_hour, per_day, guard_min_sent, per_block,
#       per_network, has_network (1 or 0), refuses (1 or 0).
# Answers {1, guarded_alarm, over_scope, over_alarm} when a code may go
# (over_scope '' unless a cap was reached and refusing is off), or
# {0, scope, retry_after_ms, alarm}. An alarm is 1 the first time in an hour.
_RESERVE = """
local now = tonumber(ARGV[1])
local member = ARGV[2]
local per_hour = tonumber(ARGV[3])
local per_day = tonumber(ARGV[4])
local guard_min_sent = tonumber(ARGV[5])
local per_block = tonumber(ARGV[6])
local per_network = tonumber(ARGV[7])
local has_network = ARGV[8] == '1'
local refuses = ARGV[9] == '1'
local hour_ms = 3600000
local day_ms = 86400000

local function wait_for(key, window, cap, count)
  -- The moment enough of the oldest codes leave the window for one more.
  local entry = redis.call('ZRANGEBYSCORE', key, now - window + 1, '+inf',
    'WITHSCORES', 'LIMIT', count - cap, 1)
  return tonumber(entry[2]) + window - now
end

local function first_this_hour(key)
  if redis.call('SET', key, '1', 'NX', 'PX', hour_ms) then
    return 1
  end
  return 0
end

redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - day_ms)
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now - hour_ms)
local day = redis.call('ZCARD', KEYS[1])
local hour = redis.call('ZCOUNT', KEYS[1], now - hour_ms + 1, '+inf')
local used = redis.call('ZCARD', KEYS[2])

-- The first cap reached: refused when refusing is on, otherwise noted and
-- the code goes on.
local over = ''
local over_alarm = 0
local function reached(scope, key, window, cap, count, alarm_key)
  local alarm = 0
  if alarm_key then
    alarm = first_this_hour(alarm_key)
  end
  if refuses then
    return {0, scope, wait_for(key, window, cap, count), alarm}
  end
  over = scope
  over_alarm = alarm
  return nil
end

local refused = nil
if day >= per_day then
  refused = reached('day', KEYS[1], day_ms, per_day, day, KEYS[6])
elseif hour >= per_hour then
  refused = reached('hour', KEYS[1], hour_ms, per_hour, hour, KEYS[7])
end
if refused then return refused end

redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', now - hour_ms)
local block = redis.call('ZCARD', KEYS[3])
if over == '' and block >= per_block then
  refused = reached('block', KEYS[3], hour_ms, per_block, block, KEYS[8])
  if refused then return refused end
end

if has_network then
  redis.call('ZREMRANGEBYSCORE', KEYS[4], '-inf', now - hour_ms)
  local network = redis.call('ZCARD', KEYS[4])
  if over == '' and network >= per_network then
    refused = reached('network', KEYS[4], hour_ms, per_network, network, KEYS[9])
    if refused then return refused end
  end
end

redis.call('ZADD', KEYS[1], now, member)
redis.call('PEXPIRE', KEYS[1], day_ms)
redis.call('ZADD', KEYS[3], now, member)
redis.call('PEXPIRE', KEYS[3], hour_ms)
if has_network then
  redis.call('ZADD', KEYS[4], now, member)
  redis.call('PEXPIRE', KEYS[4], hour_ms)
end

local alarm = 0
if hour + 1 >= guard_min_sent and used * 4 < hour + 1 then
  alarm = first_this_hour(KEYS[5])
end
return {1, alarm, over, over_alarm}
"""

# KEYS: used, sent. ARGV: now_ms, the code's id.
# A code's id as its member, so a code used twice (or replayed through a
# path that refuses after the match) counts once. Only a code the budget
# counted (its id in `sent`) is counted used: a code sent past the budget
# on a pass would otherwise raise the share used and hide an attack.
_USED = """
if not redis.call('ZSCORE', KEYS[2], ARGV[2]) then
  return 0
end
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', tonumber(ARGV[1]) - 3600000)
redis.call('ZADD', KEYS[1], ARGV[1], ARGV[2])
redis.call('PEXPIRE', KEYS[1], 3600000)
return 1
"""


@dataclass(frozen=True)
class Reserved:
    """A code may go. `guarded` says this code began guarded mode's alarm."""

    guarded: bool


def network_of(address: str) -> str | None:
    """The IPv6 /64 an address belongs to, or None for anything else.

    IPv4, an IPv4 address written as IPv6 (`::ffff:1.2.3.4`, which is an
    IPv4 caller behind a dual-stack socket) and anything unreadable get no
    network cap: see the module docstring for why IPv4 has none.
    """
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return None
    if not isinstance(parsed, ipaddress.IPv6Address) or parsed.ipv4_mapped:
        return None
    network = ipaddress.IPv6Network((parsed, IPV6_NETWORK_PREFIX), strict=False)
    return str(network)


def block_of(phone: str) -> str:
    """The block of 10,000 neighbouring numbers `phone` is in (E.164)."""
    return phone[:-BLOCK_DIGITS]


# When this process last told the founders Valkey could not be reached. Kept
# here, not in Valkey, because Valkey is what cannot be reached.
_unreachable_alarmed_at: float | None = None
_UNREACHABLE_ALARM_EVERY_SECONDS = 3600
_clock = time.monotonic  # patched by tests, never time.monotonic itself


def _unreachable(exc: redis.RedisError) -> None:
    """Log Valkey being out of reach: an error once an hour per process, so
    the founders hear of it without a report per request, and a warning the
    rest of the time."""
    global _unreachable_alarmed_at
    now = _clock()
    if (
        _unreachable_alarmed_at is None
        or now - _unreachable_alarmed_at >= _UNREACHABLE_ALARM_EVERY_SECONDS
    ):
        _unreachable_alarmed_at = now
        logger.error("auth.code_budget_unreachable error_type=%s", type(exc).__name__)
    else:
        logger.warning("auth.code_budget_unreachable error_type=%s", type(exc).__name__)


def _millis(now: datetime) -> int:
    return int(now.timestamp() * 1000)


def reserve(phone: str, address: str | None, now: datetime, *, code_id: str) -> Reserved:
    """Count code `code_id` to `phone`, asked from `address`, or refuse it.

    Call it after the per-phone caps have passed, so a request they refuse
    spends nothing here. `address` is None where no caller's address applies.
    `code_id` is the id the code's row will have, so `note_used` can tell a
    code the budget counted from one sent past it.
    Raises CodesResting, with Retry-After, when a cap is reached or Valkey
    cannot be reached.
    """
    network = network_of(address) if address else None
    keys = [
        f"{KEY_PREFIX}:sent",
        f"{KEY_PREFIX}:used",
        f"{KEY_PREFIX}:block:{block_of(phone)}",
        f"{KEY_PREFIX}:network:{network or '-'}",
        f"{KEY_PREFIX}:alarm:guarded",
        f"{KEY_PREFIX}:alarm:day",
        f"{KEY_PREFIX}:alarm:hour",
        f"{KEY_PREFIX}:alarm:block",
        f"{KEY_PREFIX}:alarm:network",
    ]
    args: list[int | str] = [
        _millis(now),
        code_id,
        settings.code_budget_per_hour,
        settings.code_budget_per_day,
        GUARD_MIN_SENT,
        settings.code_budget_per_block_hour,
        settings.code_budget_per_network_hour,
        1 if network else 0,
        1 if settings.code_budget_refuses else 0,
    ]
    try:
        answer = cast(
            "list[int | str]", get_redis().eval(_RESERVE, len(keys), *keys, *args)
        )
    except redis.RedisError as exc:
        _unreachable(exc)
        if not settings.code_budget_refuses:
            return Reserved(guarded=False)  # alarm only: the code still goes
        raise CodesResting(
            headers={"Retry-After": str(UNREACHABLE_RETRY_SECONDS)}
        ) from None

    if int(answer[0]) == 1:
        guarded = int(answer[1]) == 1
        if guarded:
            logger.error("auth.code_budget_guarded")
        over = str(answer[2])
        if over and int(answer[3]) == 1:
            logger.error("auth.code_budget_spent scope=%s refused=false", over)
        elif over:
            logger.info("auth.code_budget_reached scope=%s refused=false", over)
        return Reserved(guarded=guarded)

    scope = str(answer[1])
    retry_after = max(1, -(-int(answer[2]) // 1000))  # whole seconds, rounded up
    if int(answer[3]) == 1:
        logger.error("auth.code_budget_spent scope=%s", scope)
    else:
        logger.info("auth.code_budget_refused scope=%s", scope)
    raise CodesResting(headers={"Retry-After": str(retry_after)})


def note_used(code_id: str, now: datetime) -> None:
    """Count code `code_id` as used, once, for guarded mode's share.

    Call it only where the code is spent, after every check that could
    still refuse. Never fails the sign-in it is part of: a Valkey that
    cannot be reached is logged, and the share then reads lower, which only
    makes the alarm come sooner.
    """
    try:
        get_redis().eval(
            _USED, 2, f"{KEY_PREFIX}:used", f"{KEY_PREFIX}:sent", _millis(now), code_id
        )
    except redis.RedisError as exc:
        _unreachable(exc)
