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
- a Google Form, which asks the reader to type something in.

The lists are policy, kept short on purpose: adding a host is a one-line
change with a reason, reviewed like code.
"""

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


# Pages on those sites that send the reader on to another address. By host, then
# by how the path begins. Some hide the address in a code, so a link is refused
# for the page it opens and not only for an address seen inside it.
REDIRECT_HOSTS: tuple[str, ...] = (
    "l.instagram.com",
    "l.facebook.com",
    "lm.facebook.com",
    "l.threads.net",
    "l.threads.com",
)
REDIRECT_PATHS: tuple[str, ...] = (
    "/attribution_link",  # YouTube
    "/redir",  # YouTube's /redirect and LinkedIn's /redir/
    "/safety/go",  # LinkedIn
    "/l.php",  # Facebook
    "/flx/",  # Facebook
    "/i/redirect",  # X
    "/forms/",  # Google Forms
)
# Encoded over and over, an address is still one. Past this many times it is
# nobody's Share button.
MAX_DECODES = 5


def _carries_an_address(rest: str) -> bool:
    """Whether what follows the host holds another address, however encoded."""
    for _ in range(MAX_DECODES):
        plain = unquote(rest)
        if "//" in plain.replace("\\", "/"):
            return True
        if plain == rest:
            return False
        rest = plain
    return True


def _leads_elsewhere(host: str, path: str, rest: str) -> bool:
    """Whether the link opens a page that sends the reader on somewhere else."""
    plain_path = unquote(path).lower()
    return (
        host in REDIRECT_HOSTS
        or plain_path.startswith(REDIRECT_PATHS)
        or _carries_an_address(rest)
    )


def host_allowed(host: str, allowed: tuple[str, ...]) -> bool:
    """The host is one on the list, or a subdomain of one (www., m.)."""
    return any(host == name or host.endswith("." + name) for name in allowed)


def checked_link(url: str, allowed: tuple[str, ...]) -> str:
    """The link, if it is safe to ask someone to open; otherwise a 422.

    Raises PydanticCustomError, so it can sit in a schema's validator and
    answer like every other invalid field.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise PydanticCustomError("link_not_https", "Use a full https:// link")
    if parts.username is not None or parts.password is not None or parts.port is not None:
        raise PydanticCustomError(
            "link_not_allowed", "Use the plain link the app's Share button gives you"
        )
    if not host.isascii() or any(label.startswith("xn--") for label in host.split(".")):
        raise PydanticCustomError(
            "link_not_allowed", "That link's address is not allowed"
        )
    if not host_allowed(host, allowed):
        raise PydanticCustomError(
            "link_host_not_allowed",
            "Links must be to {hosts}. For other files, upload them instead.",
            {"hosts": ", ".join(allowed)},
        )
    if _leads_elsewhere(host, parts.path, url.split(parts.netloc, 1)[1]):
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
