import json
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    Field,
    SecretStr,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core import web_push

# Keys must carry at least 256 bits (D-008). A token_urlsafe(32) value is
# 43 characters, so 32 characters is the floor.
MIN_KEY_LENGTH = 32
# The app's own database login's password (item 97, app/db/roles.py).
APP_DATABASE_PASSWORD = re.compile(r"[A-Za-z0-9]{32,128}")
PLACEHOLDER_PREFIX = "change-me"
# The features whose routes honour a rollout share (item 92, D-160). A
# feature is added here in the same change that makes its routes check it.
ROLLOUT_FEATURES = ("brief_drafting",)


def _once_each(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """A JSON object whose keys each appear once; JSON alone keeps the last."""
    found: dict[str, object] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"feature_rollout names {key!r} twice")
        found[key] = value
    return found


# Every environment the app knows. Anything else is a typo, and a typo must
# stop the app rather than quietly count as one of these (D-044).
Environment = Literal["local", "test", "staging", "production"]

# Reached over plain HTTP on a developer's own machine.
PLAIN_HTTP_ENVIRONMENTS = frozenset({"local", "test"})

# A host name as a browser writes it in the Origin header: lower case, digits,
# dots and hyphens. An international name arrives as punycode, so this covers it.
HOST_NAME = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*")
# An Android app's own origin for passkeys: its signing key's SHA-256,
# base64url without padding (43 characters).
ANDROID_APP_ORIGIN = re.compile(r"android:apk-key-hash:[A-Za-z0-9_-]{43}")
DEFAULT_PORTS = {"http": 80, "https": 443}

# How login codes reach a phone (D-058). "fake" keeps them in memory and only
# runs in local and test; "msg91" sends them by WhatsApp through MSG91.
OtpSenderName = Literal["fake", "msg91"]
# The WhatsApp number registered with MSG91, as MSG91 writes it: country code
# then number, digits only (e.g. 919876543210).
MSG91_NUMBER = re.compile(r"91[6-9][0-9]{9}")
# WhatsApp template names: lower case letters, digits and underscores.
WHATSAPP_TEMPLATE_NAME = re.compile(r"[a-z0-9_]{1,512}")


def split_origins(raw: str) -> tuple[str, ...]:
    """The comma-separated setting as a list, blanks dropped, repeats removed."""
    entries = (entry.strip() for entry in raw.split(","))
    return tuple(dict.fromkeys(entry for entry in entries if entry))


def _is_host(host: str) -> bool:
    # Only a bracketed IPv6 address gives a host with a colon, and urlsplit
    # has already refused a malformed one, as "is not a web address".
    return ":" in host or HOST_NAME.fullmatch(host) is not None


def origin_problem(origin: str, *, allow_http: bool) -> str | None:
    """Why a browser would never send this origin, or None if it would.

    The CORS check compares strings exactly, so "https://app.com/" never
    matches the "https://app.com" a browser sends. Such an entry would not
    fail; it would silently block the dashboard. Refusing it at startup,
    with the form to write instead, turns that into a one-line fix.
    """
    if origin == "*":
        return "is a wildcard; list each website instead"
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError:
        return "is not a web address"
    scheme, host = parts.scheme, parts.hostname
    if scheme not in DEFAULT_PORTS or not host:
        return "must be a web address starting with https://"
    if scheme == "http" and not allow_http:
        return "must use https:// outside local development"
    if not _is_host(host):
        return "has a host name a browser would never send"
    canonical = f"{scheme}://{f'[{host}]' if ':' in host else host}"
    if port is not None and port != DEFAULT_PORTS[scheme]:
        canonical += f":{port}"
    if origin != canonical:
        return f"must be written exactly as a browser sends it: {canonical}"
    return None


class Settings(BaseSettings):
    """All app settings, read from environment variables (or .env locally).

    The app refuses to start if a required setting is missing or unsafe.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Environment = "local"
    # Websites allowed to call the API from a browser, comma separated
    # (e.g. "https://app.example.in"). Empty means none, which is right until
    # the brand dashboard exists. The mobile app is unaffected: CORS is a
    # browser rule (D-044).
    cors_allowed_origins: str = ""
    database_url: str
    # Connection pool (database.md section 7).
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=50)
    db_statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)
    # How long a request may wait for a free connection before it is told
    # "busy, retry" with a 503, instead of SQLAlchemy's 30 seconds and a 500
    # (item 5a, D-093).
    db_pool_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    # The app's own login's password (item 97, D-100), given only to the
    # release step (app/db/prepare.py), which sets it on the login. The app
    # itself connects with DATABASE_URL; in production that is the login.
    app_database_password: SecretStr | None = None
    # The monthly restore test (item 90, app/db/restore_check.py), given only
    # to its own task by infra: the database restored from, and the subnet
    # group and security group its scratch copy is put in. Unset everywhere
    # else; the restore test refuses to run without all three.
    restore_check_source_db: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{0,62}$"
    )
    restore_check_subnet_group: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{0,254}$"
    )
    restore_check_security_group: str | None = Field(
        default=None, pattern=r"^sg-[0-9a-f]{8,17}$"
    )
    # Requests one process works on at once. Below the pool's connections,
    # so every request let in can always get one: the load test froze a
    # process when 40 worker threads waited on 15 connections (D-092). One
    # connection stays free for the readiness check.
    max_in_flight_requests: int = Field(default=12, ge=1, le=100)
    # How long a request may wait for one of those places before the 503.
    busy_queue_ms: int = Field(default=1000, ge=0, le=10_000)
    # How long a request's body may take to arrive whole, and the longest
    # pause between two of its pieces, before a 408 (D-229). Every body we
    # take is JSON or a small form of a few kilobytes; a full 1 MiB body
    # needs about 100 KB/s to arrive within 10 s (D-229 point 4).
    body_read_seconds: float = Field(default=10, ge=1, le=60)
    body_gap_seconds: float = Field(default=5, ge=0.5, le=60)
    redis_url: str
    # Addresses or ranges we accept X-Forwarded-For from, comma separated
    # (e.g. "10.0.0.0/8,172.16.0.0/12"). Empty means trust nothing, which is
    # right for local development and any direct-to-internet deployment.
    trusted_proxies: str = ""
    # Keys the website's server signs a person's address with, so the API can
    # count that person and not the website (D-231, the outsider review's
    # CO5). Comma separated: the website signs with the first, the API accepts
    # any, so a key is rotated by putting the new one first and dropping the
    # old once both servers run it. Empty means no signed address is
    # accepted, which is right for local development; required elsewhere.
    client_ip_keys: SecretStr | None = None
    # Where rate-limit counters live. "memory://" is per process, so it only
    # works with a single process (D-003). Point it at Redis before running
    # more than one, e.g. "redis://localhost:6379/1".
    rate_limit_storage_uri: str = "memory://"
    # Signs access tokens (D-008).
    secret_key: SecretStr = Field(min_length=MIN_KEY_LENGTH)
    # Keys the HMAC of one-time codes (D-011). Must differ from secret_key.
    otp_hash_key: SecretStr = Field(min_length=MIN_KEY_LENGTH)
    # Encrypts the admins' authenticator secrets at rest (item 101, D-105),
    # so a copy of the database alone yields none of them. Must differ from
    # both keys above. Rotating it voids every enrolled authenticator.
    second_factor_key: SecretStr = Field(min_length=MIN_KEY_LENGTH)
    access_token_expire_minutes: int = Field(default=15, ge=1, le=15)
    refresh_token_expire_days: int = Field(default=30, ge=1, le=30)
    # Background jobs (D-060). Off unless this instance should run them;
    # several instances may, since DBOS shares the work between them.
    run_jobs: bool = False
    # Whether DBOS creates and upgrades its schema at start. Off in
    # production, where the app's login may not create schemas and the
    # release step does it as the owner (item 97, D-100).
    dbos_migrate_at_start: bool = True
    # Login codes (D-058). The MSG91 settings are required only when
    # otp_sender is "msg91", and checked at startup when they are.
    otp_sender: OtpSenderName = "fake"
    # The budget on codes sent to phones, across everyone (D-227;
    # app/modules/auth/code_budget.py). Every code
    # costs money and a flood of unanswered ones can get our WhatsApp sender
    # restricted, which would stop every sign-in. Per phone and per address
    # limits stay as they are; these hold across all of them.
    code_budget_per_hour: int = Field(default=120, ge=1, le=100_000)
    code_budget_per_day: int = Field(default=1_000, ge=1, le=1_000_000)
    # Per IPv6 /64 (IPv4 has none: carrier-grade NAT puts strangers behind
    # one address) and per block of 10,000 neighbouring numbers, each in any
    # hour.
    code_budget_per_network_hour: int = Field(default=20, ge=1, le=100_000)
    code_budget_per_block_hour: int = Field(default=10, ge=1, le=100_000)
    # Off: a cap reached alarms the founders and the code still goes (Adhi,
    # 11 December 2026). Refusing is turned on by a recorded decision once
    # the website keeps the pass and admin login gives one, since until then
    # a spent budget would lock out everyone, admins included.
    code_budget_refuses: bool = False
    msg91_auth_key: SecretStr | None = None
    msg91_whatsapp_number: str | None = None
    msg91_otp_template: str = "login_code"
    msg91_template_language: str = Field(default="en", pattern=r"^[a-z]{2}(_[A-Z]{2})?$")
    # The WhatsApp template that carries a direct offer's code (D-189), its
    # words the validation pack's notice for that message (constraint 6),
    # registered with MSG91 under this name. Unset, direct offers stay off
    # whatever DIRECT_OFFERS_ENABLED says: the code never goes out on the
    # login template, which says nothing about the offer.
    msg91_direct_offer_template: str | None = Field(
        default=None, pattern=r"^[a-z0-9_]{1,512}$"
    )
    # The WhatsApp number a direct offer's codes go out from (D-235, the
    # outsider review's DM1), registered with MSG91 as its own sender, never
    # the login's: blocks and reports against offer codes then count against
    # that number's own quality rating and throughput, not the login's. Meta
    # sets messaging limits per business portfolio, so only a portfolio of
    # its own keeps those apart too, a choice made outside the code. With
    # MSG91 as the sender, direct offers stay off until it is set, and the
    # app refuses to start with it equal to MSG91_WHATSAPP_NUMBER.
    msg91_direct_offer_whatsapp_number: str | None = None
    # Proof files (D-065): the private bucket infra/ creates, and its region.
    # Unset in local and test, which use the in-memory store instead.
    uploads_bucket: str | None = Field(
        default=None, pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$"
    )
    aws_region: str = Field(default="ap-south-1", pattern=r"^[a-z]{2}(-[a-z]+)+-\d$")
    # Results read from proof (D-070). Off until the validation pack says
    # whether a creator's insights may go to a processor (constraint 6).
    # On, it needs the key, checked at startup.
    proof_reading_enabled: bool = False
    anthropic_api_key: SecretStr | None = None
    proof_reader_model: str = Field(
        default="claude-opus-5-5", pattern=r"^claude-[a-z0-9]+(-[a-z0-9]+)*$"
    )
    # The most tries at reading a screenshot in any 24 hours: a ceiling on the bill if
    # something loops. The job stops at it; no request ever waits on it.
    proof_reading_daily_limit: int = Field(default=300, ge=1, le=10_000)
    # A campaign brief drafted from a brand's own words (item 40, D-156). Off
    # until the validation pack confirms a brand's text may go to a processor
    # outside India (legal.md section 3.1). On, it needs the key, checked at
    # startup. The ceiling is on tries made in any 24 hours, a cap on the bill.
    brief_drafting_enabled: bool = False
    brief_drafter_model: str = Field(
        default="claude-opus-5-5", pattern=r"^claude-[a-z0-9]+(-[a-z0-9]+)*$"
    )
    brief_drafting_daily_limit: int = Field(default=200, ge=1, le=10_000)
    # Gradual rollout (item 92, D-160): a switched-on feature reaching only a
    # share of accounts, as {"brief_drafting": 10}. Unset means everyone.
    # Only the features whose routes honour a share may be named, checked at
    # startup with the percentages. A whole number only: `true` is not "on"
    # and "10" is not 10, and a feature named twice stops startup, so what is
    # read is what was written (audit C25). Read as text here, not by the
    # settings source, so the duplicate check sees the JSON itself.
    feature_rollout: Annotated[dict[str, StrictInt], NoDecode] = Field(
        default_factory=dict
    )
    # Error tracking (D-074). Unset means off, which is right for local and
    # test. A DSN only lets a program send errors in, never read them, which
    # is why Sentry treats it as public; it is still a setting, never code.
    sentry_dsn: str | None = Field(
        default=None, pattern=r"^https://[0-9a-f]{32}@[a-z0-9.-]+/[0-9]+$"
    )
    # Which build an error came from: the image's git commit, set by infra/.
    app_release: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._+-]{1,200}$")
    # Tracing (item 3, D-094): where spans go, as an OpenTelemetry (OTLP over
    # HTTP) traces URL. Unset means off, which is right until hosting decides
    # the destination; locally a Jaeger at http://localhost:4318/v1/traces.
    traces_endpoint: str | None = Field(
        default=None,
        pattern=r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._/-]*)?$",
    )
    # The share of requests traced, 0 to 1, unless the caller already chose
    # (a `traceparent` from the app is followed either way).
    traces_sample_ratio: float = Field(default=0.1, ge=0, le=1)
    # Log lines as JSON for CloudWatch, or readable text on a laptop (D-102).
    log_format: Literal["text", "json"] = "text"
    # The version of the notice a creator reads before giving their UPI ID
    # (D-085). Its wording comes from the validation pack (constraint 6);
    # until it exists this stays unset, and adding a UPI ID is off.
    upi_notice_version: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9._-]{1,40}$"
    )
    # Passkeys (item 79, D-113): the domain they are bound to, WebAuthn's
    # relying party ID. Unset until the name and the domain exist (item 4);
    # passkeys are off until then. A passkey made for one domain never works
    # on another, so it is set once, to the domain we will keep.
    passkey_rp_id: str | None = Field(
        default=None, pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)*$"
    )
    # The name a phone shows when it offers the passkey.
    passkey_rp_name: str = Field(default="NicheConnect TN", min_length=1, max_length=64)
    # Where a passkey's answer may come from, comma-separated: the website's
    # own origins (the domain or its subdomains), and each app's
    # android:apk-key-hash:<hash>. iOS apps answer with the website's origin.
    passkey_origins: str = ""
    # Alerts in a browser (E1, D-254): our own key for push services, 32 bytes
    # as base64url (`uv run python scripts/make_push_key.py`), and how one of
    # them can reach us about it: an https:// page or a mailto: address. Both
    # or neither; without them browser alerts are off. Browsers are bound to
    # the key, so changing it turns alerts off everywhere until each visits.
    web_push_private_key: SecretStr | None = None
    web_push_contact: str | None = Field(
        default=None, pattern=r"^(https://|mailto:)[^\s<>]{3,200}$"
    )
    # Published Passports offered to search engines (item 85, D-121): the
    # feed for the website's sitemap and each Passport's structured data. Off
    # until the publish notice says search engines will show the Passport
    # (legal.md section 3.1, a Confirm item).
    passport_indexing: bool = False
    # Direct offers (D-189): a creator's memo to a brand not on the platform,
    # accepted at a link with a code. Off until the validation pack gives the
    # link page's and the code message's notice wording (constraint 6); while
    # either is still a placeholder (`deal_memo.direct_offer_notices`), the
    # feature stays off even with this on.
    direct_offers_enabled: bool = False
    # Limits a sign-in that may be a new holder of the number (AU1). Off until
    # push and email can tell the owner; see auth/return_service.py.
    account_returns_enforce: bool = False
    # Making and using recovery codes (AU1). Off, a set already made is kept.
    recovery_codes_open: bool = True
    # The quarterly city rate report's agreed-fee section (item 84, D-200):
    # built from accepted memos with one deliverable. Off until the lawyer
    # answers legal.md section 3.1's Confirm items and a founder amends D-078,
    # which says no public figure is built from a deal. A report keeps what
    # was true when it was built, so switching this on changes no past report.
    rate_report_agreed_fees: bool = False
    # A brand's cancellations after work had started, counted beside how it pays,
    # and a deal the creator had left undelivered staying so when it is cancelled
    # (item 163, D-272). Off until a lawyer has read the words both are shown in:
    # legal.md section 3.12, what we say about people.
    brand_cancellations_counted: bool = False
    # Connected Instagram and YouTube accounts (item 29, D-134): numbers read
    # from the platform with the creator's consent. Off until Meta App Review
    # and Google's verification approve the apps, and the connect notice's
    # wording exists (legal.md section 3.1). On, every setting below must be
    # set, checked at startup. The app ids are not secret; the app secrets and
    # PLATFORM_TOKEN_KEY, which encrypts the tokens at rest, are.
    platform_connections_enabled: bool = False
    platform_redirect_base: str | None = Field(
        default=None,
        pattern=r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._/-]*)?$",
    )
    meta_app_id: str | None = Field(default=None, pattern=r"^[0-9]{5,25}$")
    meta_app_secret: SecretStr | None = None
    google_client_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9.-]{10,200}\.apps\.googleusercontent\.com$"
    )
    google_client_secret: SecretStr | None = None
    platform_token_key: SecretStr | None = None
    # The version of the notice a creator reads before connecting (legal.md
    # rule 5). Its wording comes from the validation pack (constraint 6).
    connect_notice_version: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9._-]{1,40}$"
    )
    # How long what a law may require us to keep is kept after its account
    # is deleted (item 6, D-122), in days, one setting a kind. Unset means
    # kept, as the law may require: the periods come from the validation
    # pack (constraint 6) and are never guessed here. Each kind's tables are
    # in app/modules/me/account_deletion_registry.py. The upper bound only
    # catches a typo.
    retention_deal_record_days: int | None = Field(default=None, ge=1, le=36_500)
    retention_payment_record_days: int | None = Field(default=None, ge=1, le=36_500)
    retention_dispute_days: int | None = Field(default=None, ge=1, le=36_500)
    retention_proof_file_days: int | None = Field(default=None, ge=1, le=36_500)
    retention_report_days: int | None = Field(default=None, ge=1, le=36_500)
    # The IT Rules keep a takedown and its records at least 180 days (rule
    # 3(1)(g), legal.md section 3.3), so less is refused.
    retention_takedown_days: int | None = Field(default=None, ge=180, le=36_500)
    retention_admin_log_days: int | None = Field(default=None, ge=1, le=36_500)

    @field_validator(
        "sentry_dsn",
        "app_release",
        "upi_notice_version",
        "traces_endpoint",
        "passkey_rp_id",
        "web_push_contact",
        "platform_redirect_base",
        "meta_app_id",
        "google_client_id",
        "connect_notice_version",
        "retention_deal_record_days",
        "retention_payment_record_days",
        "retention_dispute_days",
        "retention_proof_file_days",
        "retention_report_days",
        "retention_takedown_days",
        "retention_admin_log_days",
        "msg91_direct_offer_template",
        "msg91_direct_offer_whatsapp_number",
        "restore_check_source_db",
        "restore_check_subnet_group",
        "restore_check_security_group",
        mode="before",
    )
    @classmethod
    def empty_is_unset(cls, value: object) -> object:
        # `SENTRY_DSN=` in .env means "off", not an address that is "".
        return None if value == "" else value

    @field_validator(
        "anthropic_api_key",
        "meta_app_secret",
        "google_client_secret",
        "platform_token_key",
        "web_push_private_key",
        mode="before",
    )
    @classmethod
    def empty_key_is_no_key(cls, value: object) -> object:
        # `ANTHROPIC_API_KEY=` in .env means "none", not an empty key.
        return None if value == "" else value

    @model_validator(mode="after")
    def passkeys_are_usable(self) -> Settings:
        """Passkeys on need somewhere to be used from, each on their domain (D-113)."""
        if self.passkey_rp_id is None:
            return self
        origins = split_origins(self.passkey_origins)
        if not origins:
            raise ValueError("passkey_rp_id is set, so PASSKEY_ORIGINS must list origins")
        allow_http = self.environment in PLAIN_HTTP_ENVIRONMENTS
        for origin in origins:
            if ANDROID_APP_ORIGIN.fullmatch(origin):
                continue
            problem = origin_problem(origin, allow_http=allow_http)
            if problem:
                raise ValueError(f"passkey origin '{origin}' {problem}")
            host = urlsplit(origin).hostname or ""
            if host != self.passkey_rp_id and not host.endswith("." + self.passkey_rp_id):
                raise ValueError(
                    f"passkey origin '{origin}' is not on {self.passkey_rp_id}"
                )
        return self

    @property
    def passkey_origin_list(self) -> tuple[str, ...]:
        return split_origins(self.passkey_origins)

    @field_validator("feature_rollout", mode="before")
    @classmethod
    def rollout_from_json(cls, value: object) -> object:
        """Read as JSON when given as text, refusing a feature named twice."""
        if isinstance(value, str):
            return (
                json.loads(value, object_pairs_hook=_once_each) if value.strip() else {}
            )
        return value

    @model_validator(mode="after")
    def rollout_names_real_features(self) -> Settings:
        """A share on a feature that ignores it, or outside 0 to 100, fails at startup."""
        for name, percent in self.feature_rollout.items():
            if name not in ROLLOUT_FEATURES:
                raise ValueError(
                    f"feature_rollout names {name!r}; only "
                    f"{', '.join(ROLLOUT_FEATURES)} honour a share"
                )
            if not 0 <= percent <= 100:
                raise ValueError(
                    f"feature_rollout for {name!r} is {percent}, not 0 to 100"
                )
        return self

    @model_validator(mode="after")
    def brief_drafting_is_usable(self) -> Settings:
        """Drafting switched on without a key fails at startup, not per draft."""
        if not self.brief_drafting_enabled:
            return self
        key = self.anthropic_api_key.get_secret_value() if self.anthropic_api_key else ""
        if not key or key.startswith(PLACEHOLDER_PREFIX):
            raise ValueError(
                "brief_drafting_enabled is on, so ANTHROPIC_API_KEY must be set"
            )
        return self

    @model_validator(mode="after")
    def proof_reading_is_usable(self) -> Settings:
        """Reading switched on without a key fails at startup, not per file."""
        if not self.proof_reading_enabled:
            return self
        key = self.anthropic_api_key.get_secret_value() if self.anthropic_api_key else ""
        if not key or key.startswith(PLACEHOLDER_PREFIX):
            raise ValueError(
                "proof_reading_enabled is on, so ANTHROPIC_API_KEY must be set"
            )
        return self

    @model_validator(mode="after")
    def platform_connections_are_usable(self) -> Settings:
        """Connections switched on with a setting missing fail at startup (D-134)."""
        if not self.platform_connections_enabled:
            return self
        plain = {
            "PLATFORM_REDIRECT_BASE": self.platform_redirect_base,
            "META_APP_ID": self.meta_app_id,
            "GOOGLE_CLIENT_ID": self.google_client_id,
            "CONNECT_NOTICE_VERSION": self.connect_notice_version,
        }
        secret = {
            "META_APP_SECRET": self.meta_app_secret,
            "GOOGLE_CLIENT_SECRET": self.google_client_secret,
            "PLATFORM_TOKEN_KEY": self.platform_token_key,
        }
        missing = [name for name, value in plain.items() if not value] + [
            name
            for name, value in secret.items()
            if value is None or value.get_secret_value().startswith(PLACEHOLDER_PREFIX)
        ]
        if missing:
            raise ValueError(
                "platform_connections_enabled is on, so these must be set: "
                + ", ".join(missing)
            )
        key = self.platform_token_key
        if key is not None and len(key.get_secret_value()) < MIN_KEY_LENGTH:
            raise ValueError(
                f"PLATFORM_TOKEN_KEY must be at least {MIN_KEY_LENGTH} characters"
            )
        if self.environment not in PLAIN_HTTP_ENVIRONMENTS and not str(
            self.platform_redirect_base
        ).startswith("https://"):
            raise ValueError(
                "PLATFORM_REDIRECT_BASE must be https outside local and test"
            )
        return self

    @field_validator("app_database_password", mode="before")
    @classmethod
    def empty_password_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("app_database_password")
    @classmethod
    def usable_app_password(cls, value: SecretStr | None) -> SecretStr | None:
        # Letters and digits, so SASLprep leaves it unchanged (app/db/roles.py).
        if value is not None and not APP_DATABASE_PASSWORD.fullmatch(
            value.get_secret_value()
        ):
            raise ValueError("must be 32 to 128 letters and digits")
        return value

    @field_validator("uploads_bucket", mode="before")
    @classmethod
    def empty_bucket_is_no_bucket(cls, value: object) -> object:
        # `UPLOADS_BUCKET=` in .env means "none", not a bucket named "".
        return None if value == "" else value

    @field_validator("cors_allowed_origins")
    @classmethod
    def usable_origins(cls, value: str, info: ValidationInfo) -> str:
        # `environment` is declared first, so it is already checked here. If
        # it failed its own check it is missing, and https is required.
        allow_http = info.data.get("environment") in PLAIN_HTTP_ENVIRONMENTS
        for origin in split_origins(value):
            problem = origin_problem(origin, allow_http=allow_http)
            if problem:
                raise ValueError(f"'{origin}' {problem}")
        return value

    @property
    def cors_origins(self) -> tuple[str, ...]:
        """The allowed websites, one per entry, as the CORS check needs them."""
        return split_origins(self.cors_allowed_origins)

    @field_validator("rate_limit_storage_uri")
    @classmethod
    def known_storage(cls, value: str) -> str:
        if not value.startswith(("memory://", "redis://", "rediss://")):
            raise ValueError("must start with memory://, redis:// or rediss://")
        return value

    @field_validator("secret_key", "otp_hash_key", "second_factor_key")
    @classmethod
    def reject_placeholder(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value().startswith(PLACEHOLDER_PREFIX):
            raise ValueError("still the .env.example placeholder; generate a real key")
        return value

    @model_validator(mode="after")
    def msg91_is_usable(self) -> Settings:
        """A half-configured provider fails at startup, not at a user's login."""
        if self.otp_sender != "msg91":
            return self
        key = self.msg91_auth_key.get_secret_value() if self.msg91_auth_key else ""
        if not key or key.startswith(PLACEHOLDER_PREFIX):
            raise ValueError("otp_sender is msg91, so MSG91_AUTH_KEY must be set")
        if not self.msg91_whatsapp_number or not MSG91_NUMBER.fullmatch(
            self.msg91_whatsapp_number
        ):
            raise ValueError(
                "otp_sender is msg91, so MSG91_WHATSAPP_NUMBER must be the "
                "registered number as digits, e.g. 919876543210"
            )
        if not WHATSAPP_TEMPLATE_NAME.fullmatch(self.msg91_otp_template):
            raise ValueError(
                "MSG91_OTP_TEMPLATE must be a WhatsApp template name: "
                "lower case letters, digits and underscores"
            )
        offer_number = self.msg91_direct_offer_whatsapp_number
        if offer_number is not None and not MSG91_NUMBER.fullmatch(offer_number):
            raise ValueError(
                "MSG91_DIRECT_OFFER_WHATSAPP_NUMBER must be the registered "
                "number as digits, e.g. 919876543210"
            )
        if offer_number is not None and offer_number == self.msg91_whatsapp_number:
            raise ValueError(
                "MSG91_DIRECT_OFFER_WHATSAPP_NUMBER must be a sender of its own, "
                "not MSG91_WHATSAPP_NUMBER: a direct offer's codes on the login's "
                "number would count their spam reports against sign-in's (D-235)"
            )
        return self

    @model_validator(mode="after")
    def web_push_is_usable(self) -> Settings:
        """Half set, or a key that is no key, fails at startup (D-254)."""
        if (self.web_push_private_key is None) != (self.web_push_contact is None):
            raise ValueError(
                "WEB_PUSH_PRIVATE_KEY and WEB_PUSH_CONTACT go together: set both or neither"
            )
        try:
            self.web_push_signer()
        except ValueError:
            # Never the reason's own text: it must not carry the key.
            raise ValueError(
                "WEB_PUSH_PRIVATE_KEY must be 32 bytes as base64url; "
                "make one with scripts/make_push_key.py"
            ) from None
        return self

    def web_push_signer(self) -> web_push.Signer | None:
        """Our key for push services, or None while browser alerts are off."""
        if self.web_push_private_key is None or self.web_push_contact is None:
            return None
        return web_push.signer(
            self.web_push_private_key.get_secret_value(), self.web_push_contact
        )

    @model_validator(mode="after")
    def traces_leave_encrypted(self) -> Settings:
        """Spans name endpoints and timings; outside a laptop they go over TLS."""
        endpoint = self.traces_endpoint
        if (
            endpoint
            and endpoint.startswith("http://")
            and self.environment not in PLAIN_HTTP_ENVIRONMENTS
        ):
            raise ValueError("TRACES_ENDPOINT must use https:// outside local and test")
        return self

    @model_validator(mode="after")
    def client_ip_keys_are_usable(self) -> Settings:
        """Without them every website user counts as one address (D-231)."""
        keys = self.client_ip_key_list()
        if not keys:
            if self.environment not in PLAIN_HTTP_ENVIRONMENTS:
                raise ValueError("CLIENT_IP_KEYS must be set outside local and test")
            return self
        if any(len(key) < MIN_KEY_LENGTH for key in keys):
            raise ValueError(
                f"each of CLIENT_IP_KEYS must be at least {MIN_KEY_LENGTH} characters"
            )
        if any(key.startswith(PLACEHOLDER_PREFIX.encode()) for key in keys):
            raise ValueError("CLIENT_IP_KEYS is still a placeholder; generate a key")
        if len(set(keys)) != len(keys):
            raise ValueError("CLIENT_IP_KEYS lists the same key twice")
        others = {
            key.get_secret_value().encode()
            for key in (
                self.secret_key,
                self.otp_hash_key,
                self.second_factor_key,
                self.platform_token_key,
            )
            if key is not None
        }
        if others & set(keys):
            raise ValueError("CLIENT_IP_KEYS must differ from every other key")
        return self

    def client_ip_key_list(self) -> tuple[bytes, ...]:
        """The keys a signed address is checked with, the signing one first."""
        raw = self.client_ip_keys.get_secret_value() if self.client_ip_keys else ""
        return tuple(key.strip().encode() for key in raw.split(",") if key.strip())

    @model_validator(mode="after")
    def a_pause_fits_the_whole_read(self) -> Settings:
        """A pause longer than the whole read would never be reached."""
        if self.body_gap_seconds > self.body_read_seconds:
            raise ValueError("BODY_GAP_SECONDS must not be above BODY_READ_SECONDS")
        return self

    @model_validator(mode="after")
    def in_flight_fits_the_pool(self) -> Settings:
        """More requests at once than connections is what froze a process."""
        connections = self.db_pool_size + self.db_max_overflow
        if self.max_in_flight_requests >= connections:
            raise ValueError(
                f"MAX_IN_FLIGHT_REQUESTS must be below DB_POOL_SIZE + "
                f"DB_MAX_OVERFLOW ({connections}), leaving a connection for "
                "the readiness check"
            )
        return self

    @model_validator(mode="after")
    def keys_must_differ(self) -> Settings:
        keys = (self.secret_key, self.otp_hash_key, self.second_factor_key)
        if len({key.get_secret_value() for key in keys}) < len(keys):
            raise ValueError(
                "secret_key, otp_hash_key and second_factor_key must be "
                "three different keys"
            )
        return self


settings = Settings()
