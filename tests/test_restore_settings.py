"""The restore task's own settings are the app's, narrowed (item 90, D-206 decision C).

`app/db/restore_settings.py` holds only what the task reads, so its task is
given no key and no Valkey address. Each field must stay the app's own
setting of that name, with the same type, default and rule, or the two would
read one environment differently; and none of the app's keys may appear.
"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.db.restore_settings import RestoreCheckSettings

KEYS = {"secret_key", "otp_hash_key", "second_factor_key", "redis_url"}
FIELDS = {
    "environment",
    "database_url",
    "restore_check_source_db",
    "restore_check_subnet_group",
    "restore_check_security_group",
    "aws_region",
    "sentry_dsn",
    "app_release",
    "log_format",
}


def test_it_holds_exactly_what_the_task_reads_and_none_of_the_keys():
    assert set(RestoreCheckSettings.model_fields) == FIELDS
    assert not KEYS & set(RestoreCheckSettings.model_fields)


@pytest.mark.parametrize("name", sorted(FIELDS))
def test_each_field_is_the_app_s_own_setting_with_the_same_rule(name):
    narrow = RestoreCheckSettings.model_fields[name]
    whole = Settings.model_fields[name]

    assert narrow.annotation == whole.annotation
    assert narrow.default == whole.default
    # Pydantic's metadata objects compare by identity; their reprs name every rule.
    assert [repr(rule) for rule in narrow.metadata] == [
        repr(rule) for rule in whole.metadata
    ]
    assert narrow.is_required() is whole.is_required()


def test_the_rules_compared_are_really_there():
    """Six of the fields carry a pattern; an empty comparison would prove nothing."""
    patterned = {
        name for name in FIELDS if RestoreCheckSettings.model_fields[name].metadata
    }

    assert patterned == {
        "restore_check_source_db",
        "restore_check_subnet_group",
        "restore_check_security_group",
        "aws_region",
        "sentry_dsn",
        "app_release",
    }


def test_it_starts_with_only_database_url():
    found = RestoreCheckSettings(  # type: ignore[call-arg]
        _env_file=None, database_url="postgresql+psycopg://a@b/c"
    )

    assert (found.environment, found.sentry_dsn, found.restore_check_source_db) == (
        "local",
        None,
        None,
    )


@pytest.mark.parametrize(
    "field", ["sentry_dsn", "app_release", "restore_check_source_db"]
)
def test_an_empty_value_means_unset_as_in_the_app(field):
    found = RestoreCheckSettings(  # type: ignore[call-arg]
        _env_file=None, database_url="postgresql+psycopg://a@b/c", **{field: ""}
    )

    assert getattr(found, field) is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sentry_dsn", "http://not-a-dsn"),
        ("restore_check_security_group", "sg-xyz"),
        ("environment", "prod"),
    ],
)
def test_a_value_the_app_would_refuse_is_refused(field, value):
    with pytest.raises(ValidationError):
        RestoreCheckSettings(  # type: ignore[call-arg]
            _env_file=None, database_url="postgresql+psycopg://a@b/c", **{field: value}
        )
