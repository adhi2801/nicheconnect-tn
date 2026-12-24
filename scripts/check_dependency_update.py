"""Every check a dependency update needs, in one command (D-239).

Run it on a branch that changes `uv.lock` or `pyproject.toml`, before the
update is merged. It runs, in order, stopping at nothing so the whole picture
shows:

1. `uv lock --check`: the lock still matches pyproject.toml.
2. The dependency audits and the licence check, **taken from
   `.github/workflows/ci.yml` itself** (the steps named in CI_STEPS), so this
   script can never drift from what CI enforces: an ignore added to CI is an
   ignore here, a new flag there is a new flag here.
3. The full test suite (`uv run pytest`), unless `--skip-suite`.
4. With `--image`: the API image built and scanned by Grype with CI's
   settings, if `grype` is on PATH. Otherwise it says so plainly; CI's image
   job still gates the merge.

Usage (from the repository root, PowerShell or any shell):
    uv run python -m scripts.check_dependency_update [--skip-suite] [--image]

Exits 0 only if every step that ran passed. Needs `bash` (Git Bash on
Windows) for the steps taken from CI, which are written for it.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
CI_STEPS = (
    "Audit dependencies for known vulnerabilities",
    "Audit every dependency group for known vulnerabilities",
    "Check dependency licences",
)
# What the audit steps write (ci.yml); removed afterwards if they were not there before.
AUDIT_FILES = ("audit-requirements.txt", "audit-all-requirements.txt")
# CI's grype gate on the API image (ci.yml, job "image").
GRYPE_GATE = (
    "grype docker:nicheconnect-api:ci -c .grype.yaml --only-fixed --fail-on negligible"
)


@dataclass(frozen=True)
class Step:
    name: str
    run: str
    env: dict[str, str]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def ci_step(name: str, workflow: str) -> Step:
    """The `run` block and `env` of the CI step with this exact name.

    Read by indentation, not by a YAML library: the script then needs nothing
    the project does not already have, and a step whose shape it cannot read
    is an error, never a silent skip.
    """
    lines = workflow.splitlines()
    header = re.compile(rf"^(\s*)- name: {re.escape(name)}\s*$")
    for i, line in enumerate(lines):
        found = header.match(line)
        if not found:
            continue
        body_indent = len(found.group(1)) + 2
        body: list[str] = []
        for following in lines[i + 1 :]:
            if following.strip() and _indent(following) < body_indent:
                break
            if (
                following.strip().startswith("- ")
                and _indent(following) == body_indent - 2
            ):
                break
            body.append(following)
        return Step(name, _block(body, "run", body_indent), _env(body, body_indent))
    raise LookupError(f"no step named {name!r} in {CI.name}")


def _block(body: list[str], key: str, indent: int) -> str:
    for j, line in enumerate(body):
        if _indent(line) == indent and line.strip().startswith(f"{key}:"):
            value = line.split(":", 1)[1].strip()
            # A literal or folded block (|, |-, |+, >, >-, >+) is read below;
            # anything else on the line is the command itself.
            if value and value[0] not in "|>":
                return value
            block = []
            for nested in body[j + 1 :]:
                if nested.strip() and _indent(nested) <= indent:
                    break
                block.append(nested[indent + 2 :])
            text = "\n".join(block).strip()
            if text:
                return text
    raise LookupError(f"step has no {key!r}")


def _env(body: list[str], indent: int) -> dict[str, str]:
    env: dict[str, str] = {}
    inside = False
    for line in body:
        if _indent(line) == indent:
            inside = line.strip() == "env:"
            continue
        if inside and line.strip() and ":" in line:
            key, value = line.strip().split(":", 1)
            env[key.strip()] = value.strip().strip('"')
    return env


def local_command(step: Step) -> str:
    """CI's command, adjusted only where the runner and this machine differ."""
    python = Path(sys.executable).as_posix()
    return step.run.replace(".venv/bin/python", python)


def run(label: str, command: list[str], env: dict[str, str] | None = None) -> bool:
    print(f"\n=== {label}\n$ {' '.join(command)[:200]}", flush=True)
    result = subprocess.run(  # noqa: S603 - our own fixed commands, or CI's own
        command, cwd=ROOT, env={**os.environ, **(env or {})}, check=False
    )
    return result.returncode == 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--skip-suite", action="store_true", help="skip the full test suite"
    )
    parser.add_argument(
        "--image", action="store_true", help="build and scan the API image"
    )
    args = parser.parse_args(argv)

    bash = shutil.which("bash")
    if bash is None:
        print("bash is needed for the steps taken from ci.yml (Git Bash on Windows).")
        return 2
    uv = shutil.which("uv") or "uv"
    workflow = CI.read_text(encoding="utf-8")
    results: list[tuple[str, bool | None]] = []

    results.append(("uv lock --check", run("uv lock --check", [uv, "lock", "--check"])))
    # The audit steps write their requirement lists into the working tree; CI's
    # runner is thrown away, a developer's checkout is not.
    leftovers = [p for p in AUDIT_FILES if not (ROOT / p).exists()]
    try:
        for name in CI_STEPS:
            step = ci_step(name, workflow)
            command = [bash, "-eo", "pipefail", "-c", local_command(step)]
            results.append((name, run(name, command, step.env)))
    finally:
        for path in leftovers:
            (ROOT / path).unlink(missing_ok=True)

    if args.skip_suite:
        results.append(("full test suite", None))
    else:
        results.append(
            ("full test suite", run("full test suite", [uv, "run", "pytest", "-q"]))
        )

    if args.image:
        built = run(
            "build the API image",
            ["docker", "build", "--target", "api", "-t", "nicheconnect-api:ci", "."],
        )
        results.append(("build the API image", built))
        if built and shutil.which("grype"):
            results.append(("grype on the API image", run("grype", GRYPE_GATE.split())))
        else:
            results.append(("grype on the API image", None))

    print("\n=== Summary")
    for label, passed in results:
        mark = "not run" if passed is None else ("pass" if passed else "FAIL")
        print(f"  {mark:8} {label}")
    return 0 if all(passed is not False for _, passed in results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
