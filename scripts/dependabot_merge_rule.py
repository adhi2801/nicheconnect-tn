"""Which Dependabot pull requests may be set to merge themselves (D-239).

A pull request this rule accepts is set to merge on its own, but only once
Adhi has approved it and every check `main` requires has passed: the ruleset
on `main` (id 27525028) still requires the code owner's review, so this rule
removes waiting, never a review. Dependabot proposes, a founder decides
(D-082).

It accepts an update only when every dependency in it moves by a patch or a
minor version, in an ecosystem whose updates the tests can judge. It refuses:

- a major version, where the changelog has to be read;
- Docker base images and OpenTofu providers, which change what runs in
  production underneath the tests;
- the embeddings stack, where a new version can move every stored vector
  (D-238 compared them by hand before taking one);
- anything it cannot read, since a refusal only means a founder merges it.

The workflow (`.github/workflows/dependabot-merge.yml`) runs this file from
`main`'s copy of the repository, never from the pull request's, and feeds it
the branch name and the pull request's first commit message, where
Dependabot writes what it changed:

    updated-dependencies:
    - dependency-name: fastapi
      dependency-version: 0.168.1
      dependency-type: direct:production
      update-type: version-update:semver-minor

Usage:
    python -m scripts.dependabot_merge_rule <branch> <commit-authors> < commit-message.txt

`<commit-authors>` is the comma-separated GitHub logins of every commit on
the pull request. Anything but Dependabot alone is refused: a commit pushed
onto a Dependabot pull request by anyone else makes it a different change.

Prints `queue=true` or `queue=false` and a `reason=` line, in the form
GitHub Actions reads from `$GITHUB_OUTPUT`. Standard library only: the
workflow runs it with the runner's own Python, nothing installed.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

ACCEPTED_TYPES = frozenset({"version-update:semver-patch", "version-update:semver-minor"})
# Ecosystems as Dependabot spells them in its branch names (dependabot/<ecosystem>/...).
REFUSED_ECOSYSTEMS = frozenset({"docker", "docker_compose", "opentofu", "terraform"})
# The embeddings stack: a new version can change every vector (D-238).
REFUSED_PACKAGES = frozenset(
    {
        "torch",
        "transformers",
        "sentence-transformers",
        "huggingface-hub",
        "tokenizers",
        "hf-xet",
        "kernels",
        "safetensors",
    }
)

_NAME = re.compile(r"^\s*-\s*dependency-name:\s*(\S+)\s*$")
_TYPE = re.compile(r"^\s*update-type:\s*(\S+)\s*$")


@dataclass(frozen=True)
class Verdict:
    queue: bool
    reason: str


def updates_in(message: str) -> list[tuple[str, str | None]]:
    """Each (dependency, update type) Dependabot listed; a missing type is None."""
    updates: list[tuple[str, str | None]] = []
    for line in message.splitlines():
        if name := _NAME.match(line):
            updates.append((name.group(1).lower(), None))
        elif (kind := _TYPE.match(line)) and updates and updates[-1][1] is None:
            updates[-1] = (updates[-1][0], kind.group(1))
    return updates


DEPENDABOT = "dependabot[bot]"


def decide(branch: str, message: str, authors: str = DEPENDABOT) -> Verdict:
    logins = {login.strip() for login in authors.split(",") if login.strip()}
    if logins != {DEPENDABOT}:
        return Verdict(False, f"commits not all by Dependabot: {authors or 'none'}")
    parts = branch.split("/")
    if len(parts) < 3 or parts[0] != "dependabot":
        return Verdict(False, f"not a Dependabot branch: {branch}")
    ecosystem = parts[1]
    if ecosystem in REFUSED_ECOSYSTEMS:
        return Verdict(False, f"{ecosystem} updates are merged by a founder")
    updates = updates_in(message)
    if not updates:
        return Verdict(False, "no updated-dependencies block to read")
    for name, kind in updates:
        if name in REFUSED_PACKAGES:
            return Verdict(False, f"{name} is in the embeddings stack")
        if kind not in ACCEPTED_TYPES:
            return Verdict(False, f"{name}: {kind or 'no update type'}")
    return Verdict(True, f"{len(updates)} patch or minor update(s)")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    verdict = decide(argv[1], sys.stdin.read(), argv[2])
    # One line each, and no newline inside the reason: $GITHUB_OUTPUT is line-based.
    print(f"queue={'true' if verdict.queue else 'false'}")
    print("reason=" + verdict.reason.replace("\n", " "))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
