"""Which Dependabot pull requests may merge themselves once approved (D-239).

The messages are built in Dependabot's format by `message()`, and one test
reads Dependabot's real commit message from pull request #184 (24 December
2026) word for word. The workflow file is checked as text too: code from a
pull request must never run with its write access, and only Dependabot's own
pull requests, with only Dependabot's commits, are ever queued.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from scripts import dependabot_merge_rule as rule

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "dependabot-merge.yml"


def message(*updates: tuple[str, str]) -> str:
    """A Dependabot commit message listing (name, update type) pairs."""
    lines = ["Bumps the group.", "", "---", "updated-dependencies:"]
    for name, kind in updates:
        lines += [
            f"- dependency-name: {name}",
            "  dependency-version: 1.2.3",
            "  dependency-type: direct:production",
            f"  update-type: version-update:semver-{kind}",
        ]
    return "\n".join([*lines, "...", "", "Signed-off-by: dependabot[bot]"])


GROUP = "dependabot/uv/python-minor-and-patch-47ec508bbe"


def test_a_group_of_minor_and_patch_updates_may_merge_itself():
    verdict = rule.decide(
        GROUP, message(("fastapi", "minor"), ("psycopg[binary]", "patch"))
    )
    assert verdict == rule.Verdict(True, "2 patch or minor update(s)")


@pytest.mark.parametrize(
    ("updates", "why"),
    [
        ((("sentry-sdk", "major"),), "sentry-sdk: version-update:semver-major"),
        # One major hidden in a group is enough to refuse the whole group.
        (
            (("fastapi", "minor"), ("boto3", "major")),
            "boto3: version-update:semver-major",
        ),
    ],
)
def test_a_major_version_is_left_to_a_founder(updates, why):
    assert rule.decide(
        "dependabot/uv/sentry-sdk-3.1.0", message(*updates)
    ) == rule.Verdict(False, why)


@pytest.mark.parametrize("package", sorted(rule.REFUSED_PACKAGES))
def test_the_embeddings_stack_is_left_to_a_founder(package):
    """A new version there can move every stored vector (D-238)."""
    verdict = rule.decide(GROUP, message(("fastapi", "patch"), (package, "patch")))
    assert verdict == rule.Verdict(False, f"{package} is in the embeddings stack")


@pytest.mark.parametrize("ecosystem", sorted(rule.REFUSED_ECOSYSTEMS))
def test_images_and_providers_are_left_to_a_founder(ecosystem):
    branch = f"dependabot/{ecosystem}/pgvector/pgvector-1.0.0-pg18-trixie"
    verdict = rule.decide(branch, message(("pgvector/pgvector", "patch")))
    assert verdict == rule.Verdict(False, f"{ecosystem} updates are merged by a founder")


@pytest.mark.parametrize(
    ("branch", "text", "why"),
    [
        (
            "feature/heritage-shell",
            message(("fastapi", "patch")),
            "not a Dependabot branch",
        ),
        ("dependabot/uv", message(("fastapi", "patch")), "not a Dependabot branch"),
        (GROUP, "Bump fastapi from 0.1 to 0.2", "no updated-dependencies block to read"),
        (
            GROUP,
            "updated-dependencies:\n- dependency-name: fastapi\n",
            "fastapi: no update type",
        ),
        (
            GROUP,
            message(("fastapi", "patch")).replace("semver-patch", "semver-patchy"),
            "fastapi: version-update:semver-patchy",
        ),
    ],
)
def test_anything_it_cannot_read_is_left_to_a_founder(branch, text, why):
    verdict = rule.decide(branch, text)
    assert verdict.queue is False
    assert why in verdict.reason


def test_the_output_is_what_github_actions_reads():
    """Two lines, key=value, through the real command line."""
    result = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
        [sys.executable, "-m", "scripts.dependabot_merge_rule", GROUP, "dependabot[bot]"],
        input=message(("fastapi", "minor")),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    )
    assert result.stdout.splitlines() == [
        "queue=true",
        "reason=1 patch or minor update(s)",
    ]


def test_the_workflow_never_runs_a_pull_requests_code_with_write_access():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "pull_request_target" not in text
    assert "ref: ${{ github.event.pull_request.base.sha }}" in text
    assert "persist-credentials: false" in text
    assert "permissions: {}" in text
    # No value from the pull request is pasted into a shell command: each
    # reaches `run` through an environment variable.
    for line in text.splitlines():
        if line.strip().startswith(("run:", "gh ", "python3 ")):
            assert "${{" not in line, line


def test_the_workflow_only_ever_asks_to_merge_once_ready():
    """`--auto` waits for the review and the required checks; a plain merge would not."""
    text = WORKFLOW.read_text(encoding="utf-8")
    merges = [line.strip() for line in text.splitlines() if "gh pr merge" in line]
    assert merges == [
        'run: gh pr merge --auto --merge "$URL"',
        'run: gh pr merge --disable-auto "$URL" || true',
    ]


# Dependabot's real commit message on pull request #184, 24 December 2026.
REAL_184 = """Bumps [sentry-sdk](https://github.com/getsentry/sentry-python) from 2.75.0 to 3.1.0.

---
updated-dependencies:
- dependency-name: sentry-sdk
  dependency-version: 3.1.0
  dependency-type: direct:production
  update-type: version-update:semver-major
...

Signed-off-by: dependabot[bot] <support@github.com>"""


def test_dependabots_real_message_is_read():
    verdict = rule.decide("dependabot/uv/sentry-sdk-3.1.0", REAL_184)
    assert verdict == rule.Verdict(False, "sentry-sdk: version-update:semver-major")
    assert rule.updates_in(REAL_184) == [("sentry-sdk", "version-update:semver-major")]


@pytest.mark.parametrize(
    "authors", ["dependabot[bot],someone", "someone", "", "dependabot[bot],unknown"]
)
def test_a_commit_by_anyone_else_is_left_to_a_founder(authors):
    """Someone pushing onto a Dependabot pull request makes it their change."""
    verdict = rule.decide(GROUP, message(("fastapi", "patch")), authors)
    assert verdict.queue is False
    assert "not all by Dependabot" in verdict.reason


def test_the_workflow_runs_only_for_dependabot_itself():
    guard = next(
        line.strip()
        for line in WORKFLOW.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("if: github.event.pull_request.user.login")
    )
    assert "github.event.pull_request.user.login == 'dependabot[bot]'" in guard
    # github.actor can be spoofed (zizmor bot-conditions); the commit authors are checked instead.
    assert "github.actor" not in guard
    assert "github.repository == 'adhi2801/nicheconnect-tn'" in guard


def test_the_workflow_passes_every_commits_author_to_the_rule():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "[.[] | .author.login" in text
    assert 'scripts.dependabot_merge_rule "$BRANCH" "$authors"' in text


def test_a_pull_request_the_rule_now_refuses_stops_being_queued():
    """A group updated in place to include, say, torch must lose its queue."""
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "if: steps.rule.outputs.queue != 'true'" in text
    assert 'run: gh pr merge --disable-auto "$URL" || true' in text
