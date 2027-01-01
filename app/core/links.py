"""Links one person gives another: only to hosts we know (item 57, D-086).

A proof link or a dispute's evidence link is something the other side is
asked to open. Accepting any https address made each one a way to send a
brand or a creator to a fake login page, which is how most marketplace
phishing works (docs/standards/trust-and-safety.md section 2). Now a link
must be on a host from a published list, and everything a phishing link
relies on is refused:

- anything but https;
- a look-alike host: `instagram.com.evil.in` and `evilinstagram.com` are not
  instagram.com, because a host matches only exactly or as a subdomain;
- a name before an @ (`https://instagram.com@evil.in` goes to evil.in);
- non-Latin or punycode hosts (`xn--`), the homograph trick;
- a port, which no real post link carries;
- a known site's own way out: its redirect pages (`l.instagram.com/?u=`,
  `youtube.com/redirect?q=`) send the reader on to any address at all, and so
  does any link carrying another site's address inside it;
- a page that asks the reader for something: a sign-in, leave for an app, a
  Google Form, a request for files.

The lists are policy, kept short on purpose: adding a host is a one-line
change with a reason, reviewed like code.
"""

import re
from typing import Annotated
from urllib.parse import unquote, urlsplit

from pydantic import AfterValidator
from pydantic_core import PydanticCustomError

# Where a creator's published post lives.
CONTENT_HOSTS: tuple[str, ...] = (
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "facebook.com",
    "fb.watch",
    "x.com",
    "twitter.com",
    "linkedin.com",
    "threads.net",
    "threads.com",
    "sharechat.com",
    "snapchat.com",
)
# Evidence in a dispute: a post, or a file kept where people keep receipts.
# These hosts can be misused too, but each is a well-known name the reader
# recognises; evidence uploaded to us, like proof files, is the better end.
EVIDENCE_HOSTS: tuple[str, ...] = (
    *CONTENT_HOSTS,
    "drive.google.com",
    "docs.google.com",
    "photos.google.com",
    "photos.app.goo.gl",
    "dropbox.com",
    "onedrive.live.com",
    "1drv.ms",
)


# Hosts that do nothing but send the reader on, or ask them to sign in.
REDIRECT_HOSTS: tuple[str, ...] = (
    "l.instagram.com",
    "l.facebook.com",
    "lm.facebook.com",
    "l.threads.net",
    "l.threads.com",
    "accounts.snapchat.com",
)
# Pages on a known site that send the reader on, or ask them to sign in, allow
# an app or hand something over. By site, then by whole steps of the path, so a
# person whose name begins with "redir" keeps their links. Some hide the address
# in a code, so the page itself is refused, not only an address seen in it.
REFUSED_PAGES: dict[str, tuple[str, ...]] = {
    "instagram.com": ("oauth", "accounts"),
    "threads.net": ("oauth", "login"),
    "threads.com": ("oauth", "login"),
    "youtube.com": ("redirect", "attribution_link", "signin"),
    "facebook.com": ("l.php", "flx", "dialog", "login", "login.php"),
    "x.com": ("i/redirect", "i/oauth2", "i/flow", "oauth", "login"),
    "twitter.com": ("i/redirect", "i/oauth2", "i/flow", "oauth", "login"),
    "linkedin.com": (
        "redir",
        "safety/go",
        "slink",
        "oauth",
        "login",
        "uas",
        "checkpoint",
    ),
    "docs.google.com": ("forms",),
    "dropbox.com": ("request", "file_requests", "oauth2", "login"),
}
# What a site adds itself to say where a link was copied from, on that site only.
# One of them may hold another address, and that is the site's own note.
TRACKING_NAMES: dict[str, frozenset[str]] = {
    "youtube.com": frozenset(
        {"embeds_referring_euri", "embeds_referring_origin", "embeds_euri"}
    ),
    "x.com": frozenset({"ref_url", "original_referer"}),
    "twitter.com": frozenset({"ref_url", "original_referer"}),
    "linkedin.com": frozenset({"lipi", "original_referer"}),
}
# Facebook puts its API's version before the page: /v19.0/dialog/oauth.
_VERSION = re.compile(r"v\d+(\.\d+)?")
# Google puts whose account it is before the page: /u/0/forms, /a/acme.in/forms.
_GOOGLE_ACCOUNT = frozenset({"u", "a"})
# A browser reads https:/evil.in as https://evil.in.
_ADDRESS = re.compile(r"//|https?:", re.IGNORECASE)
# Encoded over and over, an address is still one. Past this many times it is
# nobody's Share button.
MAX_DECODES = 5


def _decoded(text: str) -> str | None:
    """The text with every layer of %-encoding taken off, or None past the most
    a real link has. Browsers drop tabs and read a backslash as a slash."""
    for _ in range(MAX_DECODES):
        plain = unquote(text)
        if plain == text:
            return re.sub(r"[\x00-\x20\x7f]", "", plain).replace("\\", "/")
        text = plain
    return None


def _carries_an_address(host: str, query: str, fragment: str) -> bool:
    """Whether the link holds another address, however encoded."""
    notes = {
        name
        for site, names in TRACKING_NAMES.items()
        if host_allowed(host, (site,))
        for name in names
    }
    parts = [
        part for part in query.split("&") if part.partition("=")[0].lower() not in notes
    ]
    return any(
        plain is None or _ADDRESS.search(plain)
        for plain in map(_decoded, [*parts, fragment])
    )


def _leads_elsewhere(host: str, path: str) -> bool:
    """Whether the page is one that sends the reader on, or asks for something."""
    plain = _decoded(path)
    if plain is None or _ADDRESS.search(plain) or host in REDIRECT_HOSTS:
        return True
    # /redirect;x is /redirect to a site that reads what follows a semicolon.
    steps = [step.partition(";")[0].lower() for step in plain.split("/") if step]
    if "." in steps or ".." in steps:
        return True  # /x/../redirect opens /redirect
    if steps and _VERSION.fullmatch(steps[0]):
        steps = steps[1:]
    while host == "docs.google.com" and steps and steps[0] in _GOOGLE_ACCOUNT:
        steps = steps[2:]
    return any(
        host_allowed(host, (site,)) and steps[: len(page.split("/"))] == page.split("/")
        for site, pages in REFUSED_PAGES.items()
        for page in pages
    )


def host_allowed(host: str, allowed: tuple[str, ...]) -> bool:
    """The host is one on the list, or a subdomain of one (www., m.)."""
    return any(host == name or host.endswith("." + name) for name in allowed)


def checked_link(url: str, allowed: tuple[str, ...]) -> str:
    """The link, if it is safe to ask someone to open; otherwise a 422.

    Raises PydanticCustomError, so it can sit in a schema's validator and
    answer like every other invalid field.
    """
    if re.search(r"[\x00-\x20\x7f\\]", url):
        # A browser drops or rewrites these, so it would not open what we read.
        raise PydanticCustomError("link_not_allowed", "A link has no spaces in it")
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise PydanticCustomError("link_not_https", "Use a full https:// link")
    if parts.username is not None or parts.password is not None or parts.port is not None:
        raise PydanticCustomError(
            "link_not_allowed", "Use the plain link the app's Share button gives you"
        )
    if not re.fullmatch(r"[a-z0-9.-]+", host) or any(
        label.startswith("xn--") for label in host.split(".")
    ):
        raise PydanticCustomError(
            "link_not_allowed", "That link's address is not allowed"
        )
    if not host_allowed(host, allowed):
        raise PydanticCustomError(
            "link_host_not_allowed",
            "Links must be to {hosts}. For other files, upload them instead.",
            {"hosts": ", ".join(allowed)},
        )
    if _leads_elsewhere(host, parts.path) or _carries_an_address(
        host, parts.query, parts.fragment
    ):
        raise PydanticCustomError(
            "link_leads_elsewhere",
            "That link sends people on to another page. Use the post's own link, "
            "from the app's Share button",
        )
    return url


def _content(url: str) -> str:
    return checked_link(url, CONTENT_HOSTS)


def _evidence(url: str) -> str:
    return checked_link(url, EVIDENCE_HOSTS)


# For schemas: a string that must be a link on the list.
ContentLink = Annotated[str, AfterValidator(_content)]
EvidenceLink = Annotated[str, AfterValidator(_evidence)]
