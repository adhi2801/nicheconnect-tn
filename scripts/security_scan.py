"""Every scan for published security advisories, in one place (D-247).

    python scripts/security_scan.py python|website|image [--all]

Without `--all`, as `ci.yml` runs it on a push: every advisory found is
printed, and the scan fails only on one **this change brings in**, by scanning
the commit it started from the same way and comparing. An advisory published
overnight against a package we already had is a warning here, because the
change being pushed neither caused it nor can fix it.

With `--all`, as `security-scan.yml` runs it every morning: any advisory
fails. That run is what finds the warnings above, so nothing goes quiet.

What cannot be compared fails: a report that cannot be read, a starting commit
that cannot be found or scanned. Only the standard library, because CI's
website and image jobs have the runner's own Python and nothing else.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIP_AUDIT = "pip-audit@2.10.1"
# Python advisories accepted knowingly, each with who decided and why. The
# image's are in .grype.yaml, the website's in frontend/pnpm-workspace.yaml.
ACCEPTED_PYTHON = (
    # Adhi, 23 December 2026, D-237: Pillow <= 13.0.0, no fixed release yet.
    # It needs ImageMath's divide or modulo on a crafted TIFF; we never call
    # ImageMath, and Pillow opens proof files only as JPEG, PNG or WebP, so no
    # TIFF is ever decoded (tested). A test fails if Pillow moves off 13.0.0
    # with this still here.
    "CVE-2026-137940",
)
# The API's own packages and tools, strictly: one that cannot be checked
# fails. Then every group (D-125), not strictly, because torch's CPU build is
# not on PyPI; what is skipped is named in a warning. Each finding says which
# audit it is from, so a package that was only in the load test's group is
# new when a change gives it to the API.
PYTHON_AUDITS: tuple[tuple[str, list[str], list[str]], ...] = (
    ("the API", [], ["--strict"]),
    ("every group", ["--all-groups"], []),
)

EXPORT = [
    "uv",
    "export",
    "--locked",
    "--no-emit-project",
    "--no-hashes",
    "--format",
    "requirements-txt",
]

# (advisory, package). Not the version: moving from one affected release to
# another brings in nothing new.
Finding = tuple[str, str]


class CannotScan(Exception):
    """The scan has no answer, which is never the same as finding nothing."""


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    program = shutil.which(command[0])
    if program is None:
        raise CannotScan(f"{command[0]} is not installed")
    return subprocess.run(  # noqa: S603 - our own fixed commands
        [program, *command[1:]],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _must(command: list[str], cwd: Path) -> str:
    done = _run(command, cwd)
    if done.returncode != 0:
        raise CannotScan(f"{' '.join(command[:4])} failed:\n{done.stderr[-2000:]}")
    return done.stdout


def python_findings(report: str) -> set[Finding]:
    return {
        (advisory["id"], package["name"])
        for package in json.loads(report)["dependencies"]
        for advisory in package.get("vulns", [])
    }


def python_skipped(report: str) -> list[str]:
    return [
        f"{package['name']}: {package['skip_reason']}"
        for package in json.loads(report)["dependencies"]
        if "skip_reason" in package
    ]


def website_findings(report: str) -> set[Finding]:
    """A package only the build and the tests use is named so: the same one
    reaching the site a browser loads is new."""
    return {
        (
            advisory["github_advisory_id"],
            advisory["module_name"]
            + (" (tools only)" if all(f["dev"] for f in advisory["findings"]) else ""),
        )
        for advisory in json.loads(report)["advisories"].values()
    }


def image_findings(report: str) -> set[Finding]:
    return {
        (match["vulnerability"]["id"], match["artifact"]["name"])
        for match in json.loads(report)["matches"]
    }


def _read(
    read: Callable[[str], set[Finding]], report: str, status: int, errors: str
) -> set[Finding]:
    """The report's findings, or CannotScan if it is not a whole report.

    A scanner answers 1 both for "found something" and for "could not run", so
    a bad exit with nothing found is a failed scan, not a clean one.
    """
    try:
        found = read(report)
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise CannotScan(f"no readable report ({error!r}):\n{errors[-2000:]}") from error
    if status != 0 and not found:
        raise CannotScan(f"exit {status} with nothing found:\n{errors[-2000:]}")
    return found


def scan_python(tree: Path) -> set[Finding]:
    found: set[Finding] = set()
    for audited, groups, strict in PYTHON_AUDITS:
        exported = _must(
            [*EXPORT, *groups],
            tree,
        )
        with tempfile.TemporaryDirectory() as folder:
            names, report = Path(folder, "requirements.txt"), Path(folder, "report.json")
            names.write_text(exported, encoding="utf-8")
            command = ["uvx", PIP_AUDIT, "--requirement", str(names), "--no-deps"]
            command += ["--disable-pip", *strict, "--format", "json"]
            command += ["--output", str(report)]
            for accepted in ACCEPTED_PYTHON:
                command += ["--ignore-vuln", accepted]
            done = _run(command, tree)
            text = report.read_text(encoding="utf-8") if report.exists() else ""
        listed = _read(python_findings, text, done.returncode, done.stderr)
        found |= {(advisory, f"{name} ({audited})") for advisory, name in listed}
        if tree == ROOT:
            for skipped in python_skipped(text):
                print(f"::warning title=Not checked ({audited})::{skipped}")
    return found


def scan_website(tree: Path) -> set[Finding]:
    done = _run(["pnpm", "audit", "--json"], tree / "frontend")
    return _read(website_findings, done.stdout, done.returncode, done.stderr)


def scan_image(tree: Path) -> set[Finding]:
    """The API image, for anything with a fix, whatever its severity (D-064)."""
    tag = "nicheconnect-api:ci" if tree == ROOT else "nicheconnect-api:before"
    # CI's own step has just built this tree's image; only the other is built here.
    if tree != ROOT:
        _must(["docker", "build", "--target", "api", "-t", tag, "."], tree)
    command = ["grype", f"docker:{tag}", "-c", ".grype.yaml", "--only-fixed"]
    done = _run([*command, "-o", "json"], tree)
    return _read(image_findings, done.stdout, done.returncode, done.stderr)


SCANS = {"python": scan_python, "website": scan_website, "image": scan_image}


def starting_commit(env: dict[str, str], root: Path) -> str:
    """The commit this change started from.

    A push to `main` started from what `main` was before it. Anything else, a
    branch, a pull request, or the daily run of CI, started where it left
    `main`; for `main` itself that is the commit being scanned.
    """
    if env.get("GITHUB_EVENT_NAME") == "push" and env.get("GITHUB_REF") == (
        "refs/heads/main"
    ):
        before = env.get("BEFORE", "")
        # Refuses a rewritten history, and a push that names no commit.
        _must(["git", "merge-base", "--is-ancestor", before, "HEAD"], root)
        return before
    return _must(["git", "merge-base", "origin/main", "HEAD"], root).strip()


def _show(kind: str, title: str, findings: set[Finding]) -> None:
    for advisory, package in sorted(findings):
        print(f"::{kind} title={title}::{advisory} in {package}", flush=True)


def judge(
    scan: Callable[[Path], set[Finding]], everything: bool, env: dict[str, str]
) -> int:
    found = scan(ROOT)
    if not found:
        print("No known advisory.")
        return 0
    if everything:
        _show("error", "Known advisory", found)
        return 1

    start = starting_commit(env, ROOT)
    with tempfile.TemporaryDirectory() as folder:
        tree = Path(folder, "before")
        _must(["git", "worktree", "add", "--detach", str(tree), start], ROOT)
        try:
            already = scan(tree)
        finally:
            _run(["git", "worktree", "remove", "--force", str(tree)], ROOT)

    _show("warning", "Already there before this change", found & already)
    _show("error", "Brought in by this change", found - already)
    return 1 if found - already else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("what", choices=sorted(SCANS))
    parser.add_argument(
        "--all", action="store_true", help="fail on any advisory, new or not"
    )
    args = parser.parse_args(argv)
    try:
        return judge(SCANS[args.what], args.all, dict(os.environ))
    except CannotScan as error:
        print(f"::error title=The security scan could not run::{args.what}")
        print(error)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
