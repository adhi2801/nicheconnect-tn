"""Every route the app serves, against the AU1 table (`auth.returning_routes`).

The table is the contract the later AU1 slices enforce, so it must not drift
from the app. A route counts as authenticated when its dependency tree holds
the one check, `get_current_account` (an assistant's token goes through it
too), or the admin check `get_admin`, found by walking each route's
dependencies rather than trusting the committed contract. Then:

- every authenticated route is listed, and every public write is listed as
  not guarded by a session's trust;
- every entry is a real route, so the table cannot outlive the code;
- nothing reads the bearer token outside those two checks (S7), so no route
  can sign someone in past the trust a later slice adds there;
- each step-up action is judged by the class of the routes that spend it (L2);
- the totals per class are pinned, so a reclassification is a visible
  decision in review.
"""

import re
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from fastapi import APIRouter, Depends, FastAPI, Header
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from fastapi.security.base import SecurityBase

from app.core.errors import _leaf_routes
from app.main import app
from app.modules.auth.dependencies import get_admin, get_current_account
from app.modules.auth.returning_routes import (
    READ_ROUTES,
    STEP_UP_CLASS,
    STEP_UP_ROUTES,
    UNGUARDED,
    WRITE_ROUTES,
    ReturnClass,
    class_of,
)
from app.modules.auth.step_up_service import STEP_UP_HEADER, StepUpAction

Route = tuple[str, str]
APP_DIR = Path(__file__).resolve().parents[3] / "app"

# The only dependencies that may read the bearer token: the one check and the
# admin check, which both hand it to `_authenticate`.
TOKEN_READERS: set[Callable[..., Any]] = {get_current_account, get_admin}
# Source files that read the Authorization header by hand, each with why.
# None of them decides who the caller is.
RAW_HEADER_READERS: dict[str, str] = {
    "app/modules/auth/dependencies.py": (
        "idempotency_identity: groups a retry with its original by account; "
        "it grants nothing"
    ),
    "app/core/idempotent_route.py": (
        "the fallback key for a retry when no account resolves; grants nothing"
    ),
}
RAW_HEADER_READ = re.compile(
    r"""headers(\.get\(|\[)\s*["']authorization["']""", re.IGNORECASE
)
# The raw ASGI form, as middleware reads it (scope["headers"] holds bytes).
RAW_ASGI_READ = re.compile(r"""b["']authorization["']""", re.IGNORECASE)
# The only routes that are not API routes: FastAPI's own documentation pages.
DOC_ROUTES = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}

# AU1 appendix A and B totals (proposal revision 7, approved 24 December 2026),
# and the older open deals' cards (approved 25 December 2026).
# Then recovery codes, and the browser alerts of D-254, closed to a limited sign-in.
WRITE_TOTALS = {
    ReturnClass.HELD: 56,
    ReturnClass.PROOF_ONLY: 58,
    ReturnClass.SCOPED: 9,
    ReturnClass.ALLOWED: 5,
    ReturnClass.ALLOWED_BADGE: 4,
    ReturnClass.EXEMPT: 10,
    ReturnClass.PUBLIC: 10,
    ReturnClass.TRIGGER: 4,
    ReturnClass.CARRY: 1,
}
READ_TOTALS = {
    ReturnClass.SEALED: 44,
    ReturnClass.MINIMAL: 26,
    ReturnClass.OPEN: 12,
    ReturnClass.EXEMPT: 10,
    ReturnClass.PROOF_ONLY: 3,
    ReturnClass.SCOPED: 1,
}


def walk(dependant: Dependant) -> Iterator[tuple[Dependant, Dependant | None]]:
    """Every dependency in the tree, with the one that asked for it."""
    stack: list[tuple[Dependant, Dependant | None]] = [(dependant, None)]
    while stack:
        node, parent = stack.pop()
        yield node, parent
        stack.extend((child, node) for child in node.dependencies)


def calls(route: APIRoute) -> set[Any]:
    return {node.call for node, _ in walk(route.dependant) if node.call is not None}


def operations(application: FastAPI) -> Iterator[tuple[Route, APIRoute]]:
    for route in _leaf_routes(application.routes):
        if isinstance(route, APIRoute):
            for method in sorted(route.methods):
                yield (method, route.path), route


def is_authenticated(route: APIRoute) -> bool:
    return bool(calls(route) & TOKEN_READERS)


def unlisted(application: FastAPI) -> list[str]:
    """What the table gets wrong about an app, one line per route."""
    faults = []
    for key, route in operations(application):
        method, path = key
        found = class_of(method, path)
        if is_authenticated(route):
            if found is None:
                faults.append(f"{method} {path}: authenticated but not in the table")
            elif found in UNGUARDED:
                faults.append(f"{method} {path}: authenticated but listed {found}")
            elif (found is ReturnClass.EXEMPT) != (get_admin in calls(route)):
                faults.append(f"{method} {path}: exempt is for admin routes only")
        elif method != "GET" and found not in UNGUARDED:
            faults.append(f"{method} {path}: public write listed {found}")
        elif method == "GET" and found is not None:
            faults.append(f"{method} {path}: public read listed {found}")
    return faults


def token_readers(application: FastAPI) -> list[str]:
    """Routes whose dependencies read the bearer token outside the checks."""
    faults = []
    for (method, path), route in operations(application):
        for node, parent in walk(route.dependant):
            reads_bearer = isinstance(node.call, SecurityBase)
            reads_header = any(
                (field.alias or "").lower() == "authorization"
                for field in node.header_params
            )
            if reads_header or (
                reads_bearer and (parent is None or parent.call not in TOKEN_READERS)
            ):
                faults.append(f"{method} {path}: {getattr(parent, 'call', node.call)}")
    return faults


def test_the_routes_are_found():
    """Guards the tests below: with no routes they would pass, checking nothing."""
    authenticated = [k for k, r in operations(app) if is_authenticated(r)]
    assert len(authenticated) >= 200
    assert len(list(operations(app))) >= 220


def test_every_authenticated_route_and_public_write_is_classified():
    assert unlisted(app) == []


def test_every_entry_is_a_real_route():
    served = {key for key, _ in operations(app)}
    stale = sorted((set(WRITE_ROUTES) | set(READ_ROUTES)) - served)
    assert stale == []


def test_a_route_added_unlisted_is_caught():
    """A new authenticated route fails the walk until the table names it."""
    extra = APIRouter()

    @extra.post("/api/v1/me/new-thing")
    def new_thing(account: Any = Depends(get_current_account)) -> None:
        return None

    probe = FastAPI()
    probe.include_router(extra)
    assert unlisted(probe) == [
        "POST /api/v1/me/new-thing: authenticated but not in the table"
    ]


def test_only_the_checks_read_the_bearer_token():
    assert token_readers(app) == []


def test_a_second_reader_of_the_token_is_caught():
    rogue_bearer = HTTPBearer(auto_error=False)

    def own_check(credentials: Any = Depends(rogue_bearer)) -> None:
        return None

    probe = FastAPI()

    @probe.post("/bearer")
    def bearer(_: None = Depends(own_check)) -> None:
        return None

    @probe.post("/header")
    def header(authorization: str | None = Header(default=None)) -> None:
        return None

    faults = token_readers(probe)
    assert len(faults) == 2
    assert faults[0].startswith("POST /bearer")
    assert faults[1].startswith("POST /header")


def test_no_code_reads_the_authorization_header_by_hand():
    readers = sorted(
        path.relative_to(APP_DIR.parent).as_posix()
        for path in APP_DIR.rglob("*.py")
        if RAW_HEADER_READ.search(path.read_text(encoding="utf-8"))
    )
    assert readers == sorted(RAW_HEADER_READERS)


def test_no_middleware_reads_the_token_from_the_raw_request():
    """Middleware sees the header as bytes in scope["headers"]; none may look for it."""
    readers = [
        path.relative_to(APP_DIR.parent).as_posix()
        for path in APP_DIR.rglob("*.py")
        if RAW_ASGI_READ.search(path.read_text(encoding="utf-8"))
    ]
    assert readers == []


def test_every_route_is_an_api_route_or_a_documentation_page():
    """A websocket or plain route would be skipped by every check above."""
    others = {
        getattr(route, "path", repr(route))
        for route in _leaf_routes(app.routes)
        if not isinstance(route, APIRoute)
    }
    assert others == DOC_ROUTES


def test_the_api_description_agrees_on_which_routes_need_a_login():
    """FastAPI's own reading, independent of the walk above.

    A login added at `include_router(..., dependencies=...)` or on the app shows
    up in the OpenAPI document's `security` even if the walk misses it, so the
    two must name exactly the same operations.
    """
    described = {
        (method.upper(), path)
        for path, operations_at in app.openapi()["paths"].items()
        for method, operation in operations_at.items()
        if isinstance(operation, dict) and operation.get("security")
    }
    walked = {key for key, route in operations(app) if is_authenticated(route)}
    assert described == walked


def test_only_the_one_check_decodes_an_access_token():
    pattern = re.compile(r"\bdecode_access_token\b")
    users = sorted(
        path.relative_to(APP_DIR.parent).as_posix()
        for path in APP_DIR.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    )
    assert users == ["app/modules/auth/dependencies.py", "app/modules/auth/tokens.py"]


def test_every_step_up_action_is_classified():
    assert set(STEP_UP_CLASS) == set(get_args(StepUpAction))


def test_the_step_up_routes_are_those_that_take_a_code():
    """Every non-admin route that takes a Step-Up-Code header is listed under
    an action, so no action's class can miss a route it guards."""
    takes_code = {
        key
        for key, route in operations(app)
        if WRITE_ROUTES.get(key) is not ReturnClass.EXEMPT
        and any(
            field.alias == STEP_UP_HEADER
            for node, _ in walk(route.dependant)
            for field in node.header_params
        )
    }
    listed = set().union(*STEP_UP_ROUTES.values())
    assert takes_code == listed


@pytest.mark.parametrize("action", sorted(STEP_UP_CLASS))
def test_a_step_up_action_is_judged_as_its_routes(action):
    classes = {WRITE_ROUTES[route] for route in STEP_UP_ROUTES[action]}
    assert classes == {STEP_UP_CLASS[action]}
    assert STEP_UP_CLASS[action] in {ReturnClass.PROOF_ONLY, ReturnClass.SCOPED}


def test_the_totals_are_pinned():
    assert Counter(WRITE_ROUTES.values()) == WRITE_TOTALS
    assert Counter(READ_ROUTES.values()) == READ_TOTALS
    assert len(WRITE_ROUTES) == 157
    assert len(READ_ROUTES) == 96
