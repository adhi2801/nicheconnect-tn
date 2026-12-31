"""The API contract, checked as a whole rather than one endpoint at a time.

Per-endpoint tests prove what each endpoint does. These prove that nothing
was left out anywhere: an endpoint reachable without a login by accident,
an error the documentation never mentions, a change to the contract nobody
noticed. Each walks the whole OpenAPI document, so a new endpoint is
checked the moment it exists, without anyone remembering to add a test.
"""

import re
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import limiter
from app.main import app
from tests import openapi_snapshot

# Every operation needs a login except these, each for a stated reason.
PUBLIC = {
    ("GET", "/healthz"): "a deployment platform's liveness probe",
    ("GET", "/api/v1/features"): (
        "what the product can do now, the same for everyone, so the website "
        "can hide what is off before anyone signs in (R6)"
    ),
    ("GET", "/readyz"): "a deployment platform's readiness probe",
    ("GET", "/api/v1/campaign-templates"): (
        "festival campaign templates, the same for everyone and about no one, so "
        "the website can show them before a brand signs in (item 14)"
    ),
    (
        "GET",
        "/.well-known/security.txt",
    ): "how a researcher reports a vulnerability (RFC 9116)",
    ("POST", "/api/v1/auth/otp/request"): "how a login starts",
    ("POST", "/api/v1/auth/otp/verify"): "how a login finishes",
    (
        "POST",
        "/api/v1/auth/admin/login",
    ): "how an admin logs in: both codes in the body are the credentials (D-105)",
    (
        "POST",
        "/api/v1/auth/admin/second-factor",
    ): "how an admin sets up an authenticator: the ticket and phone code are the credentials",
    (
        "POST",
        "/api/v1/auth/refresh",
    ): "the access token has expired; the refresh token in the body is the credential",
    (
        "POST",
        "/api/v1/auth/logout",
    ): "the refresh token in the body is the credential; always 204",
    (
        "POST",
        "/api/v1/auth/passkey/options",
    ): "how a passkey login starts: nobody is known yet (D-113)",
    (
        "POST",
        "/api/v1/auth/returns/lock",
    ): "the link in an alert, with this app's account pass, is the credential (AU1)",
    (
        "POST",
        "/api/v1/auth/passkey/login",
    ): "how a passkey login finishes: the passkey's answer is the credential (D-113)",
    (
        "POST",
        "/api/v1/auth/passkey-reset",
    ): "a passkey reset: the number and its code are the credential (D-113)",
    ("GET", "/api/v1/creators/by-handle/{handle}"): "the public Creator Passport (D-036)",
    ("GET", "/api/v1/creators/indexable"): (
        "the published Passports, for the website's sitemap (item 85, D-121)"
    ),
    ("GET", "/api/v1/cities"): "cities with public figures (D-078)",
    ("GET", "/api/v1/cities/{city}/figures"): "a city's public figures (D-078)",
    (
        "GET",
        "/api/v1/rate-reports",
    ): "the published quarterly rate reports (item 84, D-200)",
    ("GET", "/api/v1/rate-reports/{quarter}"): (
        "one quarter's anonymous city rate report (item 84, D-200)"
    ),
    ("POST", "/api/v1/platforms/meta/data-deletion"): (
        "Meta's data deletion callback: Meta's signature is the credential (D-134)"
    ),
    ("POST", "/api/v1/platforms/meta/deauthorize"): (
        "Meta's deauthorize callback: Meta's signature is the credential (D-134)"
    ),
    ("GET", "/api/v1/platforms/meta/data-deletion/{confirmation_code}"): (
        "the status page Meta requires: a random code, naming no one (D-134)"
    ),
    # A direct offer's link (D-189): its token, in the `Offer-Token` header,
    # is the credential, held by whoever the creator sent it to.
    ("GET", "/api/v1/direct-offer-link"): (
        "a direct offer's link: its token is the credential (D-189)"
    ),
    ("POST", "/api/v1/direct-offer-link/stop"): (
        "stopping a creator's direct offers: the link's token is the credential (D-189)"
    ),
    ("POST", "/api/v1/auth/direct-offer-link/code"): (
        "a code to the offer's number: the link's token names it (D-189)"
    ),
    ("POST", "/api/v1/auth/direct-offer-link/accept"): (
        "accepting a direct offer: the token and the number's code are the credential (D-189)"
    ),
}

# The admin API answers anyone who is not an admin, a caller without a token
# included, exactly as a path that does not exist: 404, never 401, so it
# cannot be found by probing (D-061). Held to that instead of to 401.
ADMIN_PREFIX = "/api/v1/admin/"

PROBLEM_TYPE = "application/problem+json"
WRITE_METHODS = {"post", "patch", "put", "delete"}


def operations() -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (method.upper(), path, operation)
        for path, item in openapi_snapshot.current()["paths"].items()
        for method, operation in item.items()
    ]


def label(method: str, path: str) -> str:
    return f"{method} {path}"


# --- who can call what --------------------------------------------------------------


def test_the_public_list_names_only_real_operations():
    real = {(method, path) for method, path, _ in operations()}

    assert set(PUBLIC) <= real, set(PUBLIC) - real


def test_every_other_operation_refuses_a_request_without_a_token():
    """Called for real, without a token: the answer must be 401 before anything
    else happens. A placeholder id stands in for every path parameter."""
    client = TestClient(app)
    limiter.enabled = False
    try:
        reachable = []
        for method, path, _ in operations():
            if (method, path) in PUBLIC:
                continue
            url = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
            body = {} if method.lower() in WRITE_METHODS else None
            response = client.request(method, url, json=body)
            expected = 404 if path.startswith(ADMIN_PREFIX) else 401
            if response.status_code != expected:
                reachable.append(f"{label(method, path)} -> {response.status_code}")
    finally:
        limiter.enabled = True

    assert reachable == [], "Reachable without a login: " + "; ".join(reachable)


# --- what the documentation promises ------------------------------------------------


def test_every_operation_is_described_with_a_summary_and_a_description():
    missing = [
        label(method, path)
        for method, path, op in operations()
        if not op.get("summary") or not op.get("description")
    ]

    assert missing == [], missing


def test_every_successful_answer_has_a_documented_shape():
    missing = []
    for method, path, op in operations():
        success = {code: r for code, r in op["responses"].items() if code.startswith("2")}
        # JSON nearly everywhere; plain text for /.well-known/security.txt.
        described = all(
            code == "204"
            or (
                r.get("content")
                and all(media.get("schema") for media in r["content"].values())
            )
            for code, r in success.items()
        )
        if not success or not described:
            missing.append(label(method, path))

    assert missing == [], missing


def test_every_operation_documents_its_rate_limit():
    missing = [
        label(method, path)
        for method, path, op in operations()
        if "429" not in op["responses"]
    ]

    assert missing == [], missing


def test_every_operation_behind_a_login_documents_401():
    missing = [
        label(method, path)
        for method, path, op in operations()
        if (method, path) not in PUBLIC
        # Admin routes document the 404 they give instead (D-061).
        and ("404" if path.startswith(ADMIN_PREFIX) else "401") not in op["responses"]
    ]

    assert missing == [], missing


# Read as raw bytes, because Meta's signature covers them exactly; no field
# is validated, so these can never answer 422. A bad body is 400
# `invalid_signed_request`, proved in test_connections_api.py.
READ_RAW = {
    ("POST", "/api/v1/platforms/meta/data-deletion"),
    ("POST", "/api/v1/platforms/meta/deauthorize"),
}


def test_every_operation_that_takes_input_documents_422():
    missing = [
        label(method, path)
        for method, path, op in operations()
        if (op.get("parameters") or op.get("requestBody"))
        and (method.upper(), path) not in READ_RAW
        and "422" not in op["responses"]
    ]

    assert missing == [], missing


def test_every_operation_that_takes_a_body_documents_400():
    """A body that is not valid UTF-8 is refused before any field is read."""
    missing = [
        label(method, path)
        for method, path, op in operations()
        if op.get("requestBody") and "400" not in op["responses"]
    ]

    assert missing == [], missing


def test_an_unreadable_body_really_answers_400():
    """The document above is only worth anything if this is what happens."""
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/otp/request",
            content=b'\x1c\x8f\x9dd\xc2"\x9ais9',
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 400
    assert response.headers["content-type"].startswith(PROBLEM_TYPE)
    assert response.json()["code"] == "bad_request"


def test_a_readable_body_that_is_not_json_still_answers_422():
    """400 is for bytes we cannot read, not for a body we can read and reject."""
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/auth/otp/request",
            content=b"not-json",
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 422
    assert response.json()["code"] == "validation_failed"


def test_every_documented_error_uses_the_one_error_format():
    """backend.md section 3: one error shape everywhere, RFC 9457 Problem Details."""
    wrong = [
        f"{label(method, path)} {code}"
        for method, path, op in operations()
        for code, response in op["responses"].items()
        if int(code) >= 400 and PROBLEM_TYPE not in response.get("content", {})
    ]

    assert wrong == [], wrong


# --- the contract itself ------------------------------------------------------------------


def test_the_contract_matches_the_committed_copy():
    committed, current = openapi_snapshot.committed(), openapi_snapshot.current()
    if committed == current:
        return

    changed = sorted(
        path
        for path in set(committed["paths"]) | set(current["paths"])
        if committed["paths"].get(path) != current["paths"].get(path)
    )
    schemas = sorted(
        name
        for name in set(committed["components"]["schemas"])
        | set(current["components"]["schemas"])
        if committed["components"]["schemas"].get(name)
        != current["components"]["schemas"].get(name)
    )
    pytest.fail(
        "The API contract changed. If that is intended, refresh the committed copy "
        "and commit it with the change: uv run python -m "
        f"tests.openapi_snapshot\nPaths: {changed}\nSchemas: {schemas}"
    )


def test_no_two_schemas_share_a_name():
    """The contract names each schema by its class name, so two classes with
    one name become one schema, and the second silently replaces the first.
    A search note named NoteRead once replaced the deal memo's notes in the
    contract (D-158) and only the regenerated screen types showed it."""
    import pydantic

    def subclasses(cls: type) -> list[type]:
        found = []
        for sub in cls.__subclasses__():
            found += [sub, *subclasses(sub)]
        return found

    modules_of: dict[str, set[str]] = {}
    for cls in subclasses(pydantic.BaseModel):
        if cls.__module__.startswith("app.") and "[" not in cls.__name__:
            modules_of.setdefault(cls.__name__, set()).add(cls.__module__)

    assert len(modules_of) > 100, "the app's schemas were not found"
    shared = {name: sorted(mods) for name, mods in modules_of.items() if len(mods) > 1}
    assert shared == {}
