"""The monthly restore test's own settings: only what it reads (item 90, D-206 decision C).

The task is given, by `infra/modules/app/restore_check.tf`, its environment,
its log format, Sentry's address and the release, its three settings, and,
for the monthly restore only, one secret: DATABASE_URL, the app's own login,
used read-only on production and then on the copy. The sweep-only run is
given no DATABASE_URL (Adhi, 3 December 2026): it never connects to a
database, so it holds no login to leak; `app/db/restore_check.py` refuses a
restore without one. None of the keys the API holds (SECRET_KEY, OTP_HASH_KEY,
SECOND_FACTOR_KEY) and no Valkey address: the app's `Settings`
(`app/core/config.py`) refuses to start without them, so this task never loads
it, and a leak of this task's environment yields nothing that signs a token
or reads a login code (security.md section 9, least privilege).

Each field here is the app's own setting of the same name, with the same type
and the same rule, except that DATABASE_URL may be absent here (the sweep's):
`tests/test_restore_settings.py` fails if one drifts.
"""

from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class RestoreCheckSettings(BaseSettings):
    """The restore task's settings, read from environment variables (or .env locally)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "test", "staging", "production"] = "local"
    # Absent for the sweep-only run, which is given none (restore_check.tf).
    database_url: str | None = None
    restore_check_source_db: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{0,62}$"
    )
    restore_check_subnet_group: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9-]{0,254}$"
    )
    restore_check_security_group: str | None = Field(
        default=None, pattern=r"^sg-[0-9a-f]{8,17}$"
    )
    aws_region: str = Field(default="ap-south-1", pattern=r"^[a-z]{2}(-[a-z]+)+-\d$")
    sentry_dsn: str | None = Field(
        default=None, pattern=r"^https://[0-9a-f]{32}@[a-z0-9.-]+/[0-9]+$"
    )
    app_release: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._+-]{1,200}$")
    log_format: Literal["text", "json"] = "text"

    @field_validator(
        "database_url",
        "sentry_dsn",
        "app_release",
        "restore_check_source_db",
        "restore_check_subnet_group",
        "restore_check_security_group",
        mode="before",
    )
    @classmethod
    def empty_is_unset(cls, value: object) -> object:
        # `SENTRY_DSN=` means "none", as in the app's own settings; so does
        # `DATABASE_URL=`, so an empty one is refused as missing, before
        # anything is made, never tried as a URL.
        return None if value == "" else value
