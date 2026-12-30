"""Browser alerts' protocol, against the standards' own numbers (D-254)."""

import os
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from hypothesis import given
from hypothesis import strategies as st

from app.core import web_push
from app.core.web_push import BadSubscription, Outcome

NOW = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)
ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"

# RFC 8291 section 5 and appendix A: every value as printed there.
MESSAGE = b"When I grow up, I want to be a watermelon"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
BROWSER_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
BROWSER_PUBLIC = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcx"
    "aOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
)
SENDER_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
SENDER_PUBLIC = (
    "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIg"
    "Dll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
)
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
BODY = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml"
    "mlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
    "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)


def private(text: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(web_push.decode(text)), ec.SECP256R1())


def the_browser() -> web_push.Subscription:
    return web_push.subscription(ENDPOINT, BROWSER_PUBLIC, AUTH)


def opened(body: bytes) -> bytes:
    """What the browser does, written from RFC 8188 and 8291 apart from ours."""
    salt, size, length = body[:16], int.from_bytes(body[16:20]), body[20]
    sender, sealed = body[21 : 21 + length], body[21 + length :]
    assert (size, length) == (4096, 65)
    shared = private(BROWSER_PRIVATE).exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender)
    )

    def derive(secret, salt, info, size):
        return HKDF(hashes.SHA256(), size, salt, info).derive(secret)

    info = b"WebPush: info\0" + web_push.decode(BROWSER_PUBLIC) + sender
    keying = derive(shared, web_push.decode(AUTH), info, 32)
    padded = AESGCM(derive(keying, salt, b"Content-Encoding: aes128gcm\0", 16)).decrypt(
        derive(keying, salt, b"Content-Encoding: nonce\0", 12), sealed, None
    )
    assert padded.endswith(b"\x02")
    return padded[:-1]


def test_the_standards_own_example_comes_out_byte_for_byte():
    body = web_push._encrypt(
        MESSAGE, the_browser(), private(SENDER_PRIVATE), web_push.decode(SALT)
    )

    assert web_push.encode(body) == BODY
    assert opened(body) == MESSAGE


@given(message=st.binary(max_size=web_push.MAX_MESSAGE_BYTES))
def test_only_the_browser_can_read_it_and_no_two_are_alike(message):
    first, second = (web_push.encrypt(message, the_browser()) for _ in range(2))

    assert opened(first) == opened(second) == message
    # A new key and a new salt each time: either one repeated gives messages away.
    assert first[:16] != second[:16]
    assert first[21:86] != second[21:86]
    assert len(first) <= 4096


def test_a_message_too_long_for_some_service_is_never_sent():
    with pytest.raises(ValueError, match="at most"):
        web_push.encrypt(b"x" * (web_push.MAX_MESSAGE_BYTES + 1), the_browser())


# --- the address our server will call ------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        ENDPOINT,
        "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
        "https://web.push.apple.com/QGuQyavXutnMH",
        "https://wns2-pn1p.notify.windows.com/w/?token=BQYAAA%3d",
    ],
)
def test_each_browsers_own_service_is_taken(url):
    assert web_push.safe_endpoint(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://fcm.googleapis.com/fcm/send/a",
        "https://169.254.169.254/latest/meta-data/",
        "https://localhost/",
        "https://[::1]/",
        "https://10.0.0.5:5432/",
        "https://fcm.googleapis.com:8443/a",
        "https://fcm.googleapis.com:443/a",
        "https://fcm.googleapis.com:x/a",
        "https://fcm.googleapis.com@evil.example/a",
        "https://user:secret@fcm.googleapis.com/a",
        "https://fcm.googleapis.com.evil.example/a",
        "https://evilfcm.googleapis.com/a",
        "https://push.apple.com/a",
        "https://evilpush.apple.com/a",
        "https://evil.example/.push.apple.com",
        "https://evil.example\\@web.push.apple.com/a",
        "https://evil.example#.push.apple.com",
        "https://web.push.apple.com/a#b",
        "https://web.push.apple.com/a b",
        "https://web.push.apple.com/a\nHost: evil.example",
        "https://web.push.apple.com/" + "a" * 2048,
        "https://\uff46cm.googleapis.com/a",
        "https://[broken/a",
        # Parts that cannot be looked up: they once stopped the whole run.
        "https://.push.apple.com/a",
        "https://a..push.apple.com/a",
        "https://-a.push.apple.com/a",
        "https://a-.notify.windows.com/a",
        "https://a_b.push.apple.com/a",
        "https://" + "a" * 64 + ".push.apple.com/a",
        "https://" + "a." * 130 + "push.apple.com/a",
        "file:///etc/passwd",
        "",
    ],
)
def test_no_other_address_is_ever_called(url):
    with pytest.raises(BadSubscription):
        web_push.safe_endpoint(url)


@given(url=st.text(max_size=80) | st.from_regex(r"https://[^/]{1,40}/x", fullmatch=True))
def test_whatever_is_sent_only_a_known_host_is_accepted(url):
    try:
        taken = web_push.safe_endpoint(url)
    except BadSubscription:
        return
    host = taken.removeprefix("https://").split("/")[0].split("?")[0].lower()
    assert host in web_push._HOSTS or host.endswith(web_push._HOST_SUFFIXES)
    host.encode("idna")  # and can be looked up, whatever it is


@given(label=st.text("abz09-._", max_size=70))
def test_every_host_taken_can_be_looked_up(label):
    for suffix in web_push._HOST_SUFFIXES:
        try:
            web_push.safe_endpoint(f"https://{label}{suffix}/a")
        except BadSubscription:
            continue
        f"{label}{suffix}".encode("idna")


def test_a_host_belongs_to_one_push_service():
    assert web_push.service_of("a.b.push.apple.com") == ".push.apple.com"
    assert web_push.service_of("web.push.apple.com") == "web.push.apple.com"
    assert web_push.service_of("x.notify.windows.com") == ".notify.windows.com"
    assert web_push.service_of("fcm.googleapis.com") == "fcm.googleapis.com"


@pytest.mark.parametrize(
    ("key", "secret"),
    [
        (web_push.encode(b"\x04" + b"\x01" * 64), AUTH),  # not on the curve
        (BROWSER_PUBLIC[:-4], AUTH),
        (BROWSER_PUBLIC, web_push.encode(b"short")),
        (BROWSER_PUBLIC, web_push.encode(b"x" * 17)),
        ("not base64!", AUTH),
        (BROWSER_PUBLIC, "é"),
        ("", ""),
    ],
)
def test_keys_a_browser_could_not_have_made_are_refused(key, secret):
    with pytest.raises(BadSubscription):
        web_push.subscription(ENDPOINT, key, secret)


# --- our signature -------------------------------------------------------------------


def our_signer() -> web_push.Signer:
    return web_push.signer(SENDER_PRIVATE, "https://example.com/contact")


def test_our_signature_names_one_service_and_ends_within_a_day():
    header = our_signer().authorization(ENDPOINT, NOW)

    scheme, fields = header.split(" ", 1)
    values = dict(field.split("=", 1) for field in fields.split(", "))
    assert scheme == "vapid"
    assert values["k"] == our_signer().public_key == SENDER_PUBLIC
    claims = jwt.decode(
        values["t"],
        our_signer().key.public_key(),
        algorithms=["ES256"],
        audience="https://fcm.googleapis.com",
        options={"verify_exp": False},
    )
    ends = datetime.fromtimestamp(claims["exp"], UTC)
    assert timedelta() < ends - NOW < timedelta(hours=24)
    assert claims["sub"] == "https://example.com/contact"


@pytest.mark.parametrize("key", ["", "c2hvcnQ", web_push.encode(os.urandom(33))])
def test_a_key_of_the_wrong_length_never_starts(key):
    with pytest.raises(ValueError):
        web_push.signer(key, "https://example.com")


def test_the_address_and_the_key_never_reach_a_log():
    assert "abc123" not in repr(the_browser())
    assert (
        SENDER_PRIVATE not in repr(our_signer()) and repr(our_signer()) == "Signer(...)"
    )


# --- what the service answers --------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (201, Outcome.ACCEPTED),
        (200, Outcome.ACCEPTED),
        (404, Outcome.GONE),
        (410, Outcome.GONE),
        (408, Outcome.TRY_LATER),
        (429, Outcome.TRY_LATER),
        (500, Outcome.TRY_LATER),
        (503, Outcome.TRY_LATER),
        (302, Outcome.REFUSED),
        (400, Outcome.REFUSED),
        (403, Outcome.REFUSED),
        (413, Outcome.REFUSED),
    ],
)
def test_each_answer_means_one_thing(status, outcome):
    assert web_push.read_answer(status).outcome is outcome


@pytest.mark.parametrize(
    ("header", "wait"), [("30", 30), (None, None), ("soon", None), ("-5", None)]
)
def test_a_wait_the_service_asked_for_is_kept(header, wait):
    assert web_push.read_answer(429, header).retry_after == wait
