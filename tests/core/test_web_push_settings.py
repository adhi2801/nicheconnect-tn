"""Our key for browser alerts is right at startup, or the app stops (D-254)."""

import base64

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from scripts.make_push_key import new_key
from tests.core.test_config import load
from tests.web_push_browser import CONTACT, PUSH_KEY


def made(key: str | None, contact: str | None) -> Settings:
    return load(web_push_private_key=key, web_push_contact=contact)


@pytest.mark.parametrize("unset", [None, ""])
def test_unset_or_empty_means_off(unset):
    assert made(unset, unset).web_push_signer() is None


@pytest.mark.parametrize("contact", [CONTACT, "mailto:alerts@example.com"])
def test_both_set_gives_our_signer(contact):
    signer = made(PUSH_KEY, contact).web_push_signer()

    assert signer is not None
    assert len(base64.urlsafe_b64decode(signer.public_key + "=")) == 65


@pytest.mark.parametrize(("key", "contact"), [(PUSH_KEY, None), (None, CONTACT)])
def test_half_set_stops_the_app(key, contact):
    with pytest.raises(ValidationError, match="go together"):
        made(key, contact)


@pytest.mark.parametrize(
    "key", ["change-me-push-key", "c2hvcnQtc2VjcmV0", "A" * 43, "not base64 at all!"]
)
def test_a_key_that_is_no_key_stops_the_app_without_naming_it(key):
    with pytest.raises(ValidationError) as error:
        made(key, CONTACT)

    [problem] = error.value.errors(include_input=False, include_url=False)
    assert "WEB_PUSH_PRIVATE_KEY must be 32 bytes" in problem["msg"]
    assert key not in problem["msg"]


@pytest.mark.parametrize(
    "contact", ["http://example.com", "alerts@example.com", "mailto:"]
)
def test_a_contact_nobody_can_use_stops_the_app(contact):
    with pytest.raises(ValidationError):
        made(PUSH_KEY, contact)


def test_the_script_makes_a_new_usable_key_each_time():
    first, second = new_key(), new_key()

    assert first != second
    assert made(first, CONTACT).web_push_signer() is not None
