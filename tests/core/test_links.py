"""Links one person asks another to open: only to hosts we know (item 57).

Each refused case is a real phishing trick, so each is its own test case.
"""

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.links import (
    CONTENT_HOSTS,
    EVIDENCE_HOSTS,
    REFUSED_PAGES,
    ContentLink,
    EvidenceLink,
)

content = TypeAdapter(ContentLink)
evidence = TypeAdapter(EvidenceLink)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/reel/abc123/",
        "https://instagram.com/p/abc/",
        "https://m.youtube.com/watch?v=abc",
        "https://youtu.be/abc",
        "https://www.facebook.com/reel/123",
        "https://x.com/priya/status/1",
        "https://www.threads.net/@priya/post/1",
        "https://www.linkedin.com/posts/priya_1",
    ],
)
def test_a_post_on_a_known_platform_passes(url):
    assert content.validate_python(url) == url


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("http://www.instagram.com/reel/abc/", "link_not_https"),
        ("instagram.com/reel/abc", "link_not_https"),
        ("javascript:alert(1)", "link_not_https"),
        ("https://evil.in/instagram.com/reel", "link_host_not_allowed"),
        ("https://instagram.com.evil.in/reel/abc", "link_host_not_allowed"),
        ("https://evilinstagram.com/reel/abc", "link_host_not_allowed"),
        ("https://instagram.com@evil.in/reel/abc", "link_not_allowed"),
        ("https://user:pass@instagram.com/reel", "link_not_allowed"),
        ("https://instagram.com:8443/reel/abc", "link_not_allowed"),
        ("https://xn--nstagram-yjb.com/reel/abc", "link_not_allowed"),
        ("https://\u0456nstagram.com/reel/abc", "link_not_allowed"),  # Cyrillic i
        ("https://bit.ly/3abc", "link_host_not_allowed"),
        ("https://drive.google.com/file/d/1/view", "link_host_not_allowed"),
    ],
    ids=[
        "plain http",
        "no scheme",
        "javascript",
        "host only in the path",
        "look-alike suffix",
        "look-alike prefix",
        "name before an at sign",
        "credentials",
        "a port",
        "punycode",
        "homograph",
        "a shortener",
        "a file host is not a post",
    ],
)
def test_a_phishing_shape_is_refused_with_its_reason(url, code):
    with pytest.raises(ValidationError) as refused:
        content.validate_python(url)

    assert refused.value.errors()[0]["type"] == code


def test_evidence_may_also_be_a_file_where_people_keep_receipts():
    assert evidence.validate_python("https://drive.google.com/file/d/1/view")
    assert evidence.validate_python("https://www.dropbox.com/s/abc/receipt.png")
    with pytest.raises(ValidationError):
        evidence.validate_python("https://receipts-upi-help.in/r/1")


def test_the_refusal_names_the_hosts_that_are_allowed():
    with pytest.raises(ValidationError) as refused:
        content.validate_python("https://evil.in/x")

    assert "instagram.com" in str(refused.value)


def test_every_content_host_is_also_evidence():
    assert set(CONTENT_HOSTS) <= set(EVIDENCE_HOSTS)


EVIL = "https%3A%2F%2Fevil.in%2Flogin"


@pytest.mark.parametrize(
    "url",
    [
        f"https://l.instagram.com/?u={EVIL}",
        "https://l.instagram.com/?e=AT0hidden",
        f"https://l.facebook.com/l.php?u={EVIL}",
        "https://l.facebook.com/?h=AT0hidden",
        "https://lm.facebook.com/?h=AT0hidden",
        "https://l.threads.net/?e=AT0hidden",
        "https://l.threads.com/?e=AT0hidden",
        "https://www.facebook.com/l.php?h=AT0hidden",
        "https://www.facebook.com/flx/warn/?u=hidden",
        "https://www.youtube.com/redirect?q=evil.in",
        "https://www.YouTube.com/Redirect?q=evil.in",
        "https://www.youtube.com/%72edirect?q=evil.in",
        "https://www.youtube.com/attribution_link?u=hidden",
        "https://www.linkedin.com/redir/redirect?url=evil.in",
        "https://www.linkedin.com/safety/go?url=evil.in",
        "https://x.com/i/redirect?url=evil.in",
        "https://www.youtube.com/./redirect?q=evil.in",
        "https://www.youtube.com/x/../redirect?q=evil.in",
        "https://www.youtube.com/%2e/redirect?q=evil.in",
        "https://www.youtube.com/x%2F..%2Fredirect?q=evil.in",
        "https://www.youtube.com/.%5Credirect?q=evil.in",
        "https://www.youtube.com/redirect/?q=evil.in",
        "https://www.linkedin.com/%2e%2e/redir/redirect?url=evil.in",
        "https://www.linkedin.com/slink?code=abc",
        "https://api.twitter.com/oauth/authorize?oauth_token=1",
        "https://x.com/i/oauth2/authorize?client_id=1",
        "https://www.facebook.com/dialog/oauth?client_id=1",
        "https://www.facebook.com/v19.0/dialog/oauth?client_id=1",
        "https://www.youtube.com/redirect;x?q=evil.in",
        "https://www.youtube.com/signin?next=abc",
        "https://www.instagram.com/accounts/login/",
        "https://www.instagram.com/oauth/authorize?client_id=1",
        "https://www.threads.net/login",
        "https://www.threads.com/login",
        "https://www.threads.net/oauth/authorize?client_id=1",
        "https://www.threads.com/oauth/authorize?client_id=1",
        "https://www.facebook.com/login/?next=abc",
        "https://www.facebook.com/login.php?next=abc",
        "https://x.com/login",
        "https://x.com/i/flow/login",
        "https://x.com/oauth/authorize?oauth_token=1",
        "https://twitter.com/login",
        "https://twitter.com/i/flow/login",
        "https://twitter.com/i/redirect?url=evil.in",
        "https://twitter.com/i/oauth2/authorize?client_id=1",
        "https://www.linkedin.com/login",
        "https://www.linkedin.com/uas/login",
        "https://www.linkedin.com/oauth/v2/authorization?client_id=1",
        "https://www.linkedin.com/checkpoint/lg/login",
        "https://accounts.snapchat.com/accounts/login",
        # A page nobody has listed yet, by the address it carries.
        "https://www.youtube.com/new?u=https:/evil.in",
        "https://www.youtube.com/new/https:/evil.in",
        # Another site's tracking name is no way in.
        "https://www.instagram.com/x?ref_url=https://evil.in",
        "https://www.instagram.com/new-way-out/?to=/%09/evil.in",
        f"https://www.instagram.com/new-way-out/?to={EVIL}",
        "https://www.instagram.com/new-way-out/?to=https%253A%252F%252Fevil.in",
        "https://www.instagram.com/new-way-out/?to=//evil.in",
        "https://www.instagram.com/new-way-out/?to=%5C%5Cevil.in",
        f"https://www.instagram.com/new-way-out/#{EVIL}",
        "https://www.instagram.com//evil.in",
        "https://www.instagram.com/?to=%" + "25" * 6 + "2F",
        "https://www.instagram.com/%" + "25" * 6 + "2F",
    ],
)
def test_a_known_sites_way_out_is_refused(url):
    for links in (content, evidence):
        with pytest.raises(ValidationError) as refused:
            links.validate_python(url)
        assert refused.value.errors()[0]["type"] == "link_leads_elsewhere"


@pytest.mark.parametrize(
    "url",
    [
        "https://docs.google.com/forms/d/e/1FAIp/viewform",
        "https://docs.google.com/a/acme.in/forms/d/e/1/viewform",
        "https://docs.google.com/u/0/forms/d/e/1/viewform",
        "https://docs.google.com/a/acme.in/u/0/forms/d/e/1/viewform",
        "https://www.dropbox.com/request/abc",
        "https://www.dropbox.com/file_requests",
        "https://www.dropbox.com/login",
        "https://www.dropbox.com/oauth2/authorize?client_id=1",
    ],
)
def test_a_page_that_asks_for_something_is_not_evidence(url):
    with pytest.raises(ValidationError) as refused:
        evidence.validate_python(url)
    assert refused.value.errors()[0]["type"] == "link_leads_elsewhere"


@pytest.mark.parametrize("bad", ["\t", "\n", " ", "\\", "\x00", "\x7f"])
@pytest.mark.parametrize("url", ["https://www.you{}tube.com/x", "https://x.com/a{}b"])
def test_a_character_a_browser_drops_is_refused(url, bad):
    with pytest.raises(ValidationError) as refused:
        content.validate_python(url.format(bad))
    assert refused.value.errors()[0]["type"] == "link_not_allowed"


@pytest.mark.parametrize(
    ("site", "page"),
    [(site, page) for site, pages in REFUSED_PAGES.items() for page in pages],
)
def test_every_listed_page_is_refused_and_a_name_like_it_is_not(site, page):
    with pytest.raises(ValidationError):
        evidence.validate_python(f"https://www.{site}/{page}/x?c=1")
    assert evidence.validate_python(f"https://www.{site}/{page}mag/x?c=1")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/redirmag/reel/abc/",
        "https://twitter.com/RedirectTamil/status/20",
        "https://www.youtube.com/watch?v=abc&embeds_referring_euri=https%3A%2F%2Fa.in%2F",
        "https://x.com/priya/status/1?ref_url=https%3A%2F%2Fa.in",
        "https://onedrive.live.com/redir?resid=1&authkey=abc",
        "https://www.facebook.com/a/posts/login",
        "https://youtu.be/abc?si=x",
        "https://www.youtube.com/watch?v=a&embeds_referring_origin=https%3A%2F%2Fa.in",
        "https://x.com/priya/status/1?original_referer=https%3A%2F%2Fa.in",
        "https://twitter.com/priya/status/1?original_referer=https%3A%2F%2Fa.in",
        "https://twitter.com/priya/status/1?ref_url=https%3A%2F%2Fa.in",
        "https://docs.google.com/document/u/0/d/1AbC/edit",
        "https://docs.google.com/a/acme.in/document/d/1AbC/edit",
        "https://www.youtube.com/watch?v=abc&embeds_euri=https%3A%2F%2Fa.in%2F",
        "https://www.linkedin.com/posts/priya_1?lipi=urn%3Ali%3Apage%3Aab%2F%2Fcd",
        "https://www.linkedin.com/posts/p_1?original_referer=https%3A%2F%2Fwww.google.com",
        "https://www.youtube.com/@v2/videos",
        "https://www.instagram.com/reel/abc123/?igsh=MWQ1ZGUxMzBkMA%3D%3D",
        "https://www.instagram.com/p/abc/?utm_source=ig_web_copy_link&img_index=1",
        "https://youtu.be/abc?si=Zx-9_q",
        "https://www.youtube.com/watch?v=abc&list=PL1&index=2&t=30s",
        "https://www.facebook.com/share/r/1AbC/?mibextid=wwXIfr",
        "https://www.linkedin.com/feed/update/urn%3Ali%3Aactivity%3A7000/",
        "https://x.com/priya/status/1?s=20&t=abc",
        "https://www.threads.com/@priya/post/1?xmt=AQ%2BGz",
        "https://docs.google.com/document/d/1AbC/edit?usp=sharing",
        "https://docs.google.com/spreadsheets/d/1AbC/edit#gid=0",
        "https://drive.google.com/open?id=1AbC",
        "https://www.dropbox.com/scl/fi/abc/receipt.png?rlkey=x&st=y&dl=0",
        "https://onedrive.live.com/?cid=1&id=1%21105&resid=1",
    ],
)
def test_a_link_as_the_share_button_gives_it_passes(url):
    assert evidence.validate_python(url) == url


def test_a_host_with_an_encoded_character_is_refused():
    with pytest.raises(ValidationError) as refused:
        content.validate_python("https://evil.in%2f.x.com/a")
    assert refused.value.errors()[0]["type"] == "link_not_allowed"
