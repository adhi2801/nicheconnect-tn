"""The security scans' judgement (D-247): what fails a push, and what waits.

A push fails on an advisory it brings in and only warns about one that was
already there; the morning scan fails on both. A scan that could not run never
reads as a clean one.
"""

import json
import re
import subprocess

import pytest

from scripts import security_scan as scan

CI = (scan.ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
MORNING = (scan.ROOT / ".github/workflows/security-scan.yml").read_text(encoding="utf-8")
OLD = ("CVE-2026-0001", "pillow")
NEW = ("CVE-2026-0002", "idna")


@pytest.fixture
def judged(monkeypatch):
    """`judge` with the repository's git calls and the scans stood in for."""
    monkeypatch.setattr(scan, "starting_commit", lambda env, root: "abc")
    monkeypatch.setattr(scan, "_must", lambda command, cwd: "")
    monkeypatch.setattr(scan, "_run", lambda command, cwd: None)

    def judge(now, before, everything=False):
        return scan.judge(
            lambda tree: set(now if tree == scan.ROOT else before), everything, {}
        )

    return judge


def test_one_already_there_is_a_warning_and_passes(judged, capsys):
    assert judged(now=[OLD], before=[OLD]) == 0
    assert "::warning title=Already there before this change::CVE-2026-0001" in (
        capsys.readouterr().out
    )


def test_one_this_change_brings_in_fails_and_is_named_apart(judged, capsys):
    assert judged(now=[OLD, NEW], before=[OLD]) == 1
    shown = capsys.readouterr().out
    assert "::error title=Brought in by this change::CVE-2026-0002 in idna" in shown
    assert "::error title=Brought in by this change::CVE-2026-0001" not in shown


def test_the_same_advisory_in_another_package_is_new(judged):
    assert judged(now=[OLD, (OLD[0], "pillow-simd")], before=[OLD]) == 1


def test_one_this_change_fixes_passes(judged):
    assert judged(now=[], before=[OLD]) == 0


def test_the_morning_scan_fails_on_one_already_there(judged):
    assert judged(now=[OLD], before=[OLD], everything=True) == 1
    assert judged(now=[], before=[], everything=True) == 0


def test_a_start_that_cannot_be_scanned_fails_and_leaves_no_copy(monkeypatch):
    ran = []
    monkeypatch.setattr(scan, "starting_commit", lambda env, root: "abc")
    monkeypatch.setattr(scan, "_must", lambda command, cwd: "")
    monkeypatch.setattr(scan, "_run", lambda command, cwd: ran.append(command[:3]))

    def only_this_tree(tree):
        if tree != scan.ROOT:
            raise scan.CannotScan("the old image no longer builds")
        return {OLD}

    monkeypatch.setitem(scan.SCANS, "image", only_this_tree)
    assert scan.main(["image"]) == 2
    assert ran == [["git", "worktree", "remove"]]


@pytest.mark.parametrize(
    ("read", "report", "expected"),
    [
        (
            scan.python_findings,
            {
                "dependencies": [
                    {"name": "pillow", "vulns": [{"id": "CVE-2026-0001"}]},
                    {"name": "torch", "skip_reason": "not on PyPI"},
                    {"name": "idna", "vulns": []},
                ]
            },
            {OLD},
        ),
        (
            scan.website_findings,
            {
                "advisories": {
                    "1254464": {
                        "github_advisory_id": "GHSA-jg5c-8mvg-5wph",
                        "module_name": "pnpm",
                        "findings": [{"dev": True}, {"dev": False}],
                    },
                    "2": {
                        "github_advisory_id": "GHSA-c6wh-w8c3-cv3g",
                        "module_name": "glob",
                        "findings": [{"dev": True}],
                    },
                }
            },
            {
                ("GHSA-jg5c-8mvg-5wph", "pnpm"),
                ("GHSA-c6wh-w8c3-cv3g", "glob (tools only)"),
            },
        ),
        (
            scan.image_findings,
            {
                "matches": [
                    {
                        "vulnerability": {"id": "CVE-2026-0001"},
                        "artifact": {"name": "pillow", "version": "13.0.0"},
                    }
                ]
            },
            {OLD},
        ),
    ],
)
def test_each_scanners_report_is_read(read, report, expected):
    assert scan._read(read, json.dumps(report), 1, "") == expected


@pytest.mark.parametrize(
    ("report", "status"),
    [
        ("", 1),
        ("not json", 0),
        ("{}", 0),
        ("[]", 0),
        ('{"error": {"code": "ERR_PNPM_AUDIT_BAD_RESPONSE"}}', 1),
        # Nothing found, yet the scanner says it failed.
        ('{"advisories": {}}', 1),
    ],
)
def test_a_scan_that_did_not_run_is_never_a_clean_one(report, status):
    with pytest.raises(scan.CannotScan):
        scan._read(scan.website_findings, report, status, "")


def test_a_tool_that_is_missing_is_not_a_clean_scan(monkeypatch):
    monkeypatch.setattr(scan.shutil, "which", lambda name: None)
    assert scan.main(["website"]) == 2


@pytest.fixture
def commands(monkeypatch):
    """Every command a scan runs, and where, each answering a clean report."""
    ran = []

    def answer(command, cwd):
        ran.append((command, cwd))
        if "--output" in command:
            report = {"dependencies": [{"name": "torch", "skip_reason": "not on PyPI"}]}
            scan.Path(command[command.index("--output") + 1]).write_text(
                json.dumps(report), encoding="utf-8"
            )
        report = '{"advisories": {}, "matches": []}'
        return subprocess.CompletedProcess(command, 0, report, "")

    monkeypatch.setattr(scan, "_run", answer)
    return ran


def test_python_is_audited_twice_the_api_strictly_then_every_group(commands, capsys):
    assert scan.scan_python(scan.ROOT) == set()
    export, audit, export_all, audit_all = (command for command, _ in commands)

    assert "--locked" in export and "--all-groups" not in export
    assert "--strict" in audit
    assert "--all-groups" in export_all
    assert "--strict" not in audit_all
    for command in (audit, audit_all):
        ignored = [command[i + 1] for i, word in enumerate(command) if "--ign" in word]
        assert ignored == list(scan.ACCEPTED_PYTHON)
    assert "Not checked (every group)::torch: not on PyPI" in capsys.readouterr().out


def test_a_package_the_api_takes_from_another_group_is_new(monkeypatch):
    """Vulnerable in the load test's group already, then given to the API."""
    in_the_api = [False]

    def answer(command, cwd):
        if "--output" in command:
            seen = in_the_api[0] or "--strict" not in command
            vulns = [{"id": OLD[0]}] if seen else []
            scan.Path(command[command.index("--output") + 1]).write_text(
                json.dumps({"dependencies": [{"name": OLD[1], "vulns": vulns}]}),
                encoding="utf-8",
            )
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(scan, "_run", answer)
    before = scan.scan_python(scan.ROOT)
    in_the_api[0] = True

    assert before == {(OLD[0], "pillow (every group)")}
    assert scan.scan_python(scan.ROOT) - before == {(OLD[0], "pillow (the API)")}


def test_the_image_is_judged_on_what_has_a_fix_and_only_the_old_one_is_built(
    commands, tmp_path
):
    scan.scan_image(scan.ROOT)
    [(grype, _)] = commands
    assert grype[:2] == ["grype", "docker:nicheconnect-api:ci"]
    assert "--only-fixed" in grype
    assert ".grype.yaml" in grype

    commands.clear()
    scan.scan_image(tmp_path)
    [(build, built_in), (grype, scanned_in)] = commands
    assert build[:2] == ["docker", "build"]
    assert "nicheconnect-api:before" in build
    assert grype[1] == "docker:nicheconnect-api:before"
    assert built_in == scanned_in == tmp_path  # its own accepted list, too


def test_the_website_is_audited_where_its_lock_is(commands, tmp_path):
    scan.scan_website(tmp_path)
    assert commands == [(["pnpm", "audit", "--json"], tmp_path / "frontend")]


@pytest.fixture
def repo(tmp_path):
    """main at its second commit, and a branch one commit past it."""

    def git(*command: str) -> str:
        return subprocess.run(  # noqa: S603 - fixed argv
            ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *command],  # noqa: S607
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit(message: str) -> str:
        git("commit", "-q", "--allow-empty", "-m", message)
        return git("rev-parse", "HEAD")

    git("init", "-q", "-b", "main")
    first, second = commit("first"), commit("second")
    git("update-ref", "refs/remotes/origin/main", second)
    return tmp_path, git, commit, first, second


def on_main(before: str) -> dict[str, str]:
    return {
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_REF": "refs/heads/main",
        "BEFORE": before,
    }


def test_a_push_to_main_started_from_what_main_was(repo):
    root, _, _, first, _ = repo
    assert scan.starting_commit(on_main(first), root) == first


@pytest.mark.parametrize("event", ["push", "pull_request"])
def test_a_branch_started_where_it_left_main(repo, event):
    root, git, commit, _, second = repo
    git("switch", "-q", "-c", "work")
    commit("third")
    env = {"GITHUB_EVENT_NAME": event, "GITHUB_REF": "refs/heads/work", "BEFORE": "x"}
    assert scan.starting_commit(env, root) == second


def test_the_daily_run_of_main_started_from_itself(repo):
    root, _, _, _, second = repo
    env = {"GITHUB_EVENT_NAME": "schedule", "GITHUB_REF": "refs/heads/main"}
    assert scan.starting_commit(env, root) == second


@pytest.mark.parametrize("before", ["", "0" * 40, "f" * 40])
def test_a_push_that_does_not_say_where_it_started_cannot_be_judged(repo, before):
    root = repo[0]
    with pytest.raises(scan.CannotScan):
        scan.starting_commit(on_main(before), root)


def test_history_rewritten_under_main_cannot_be_judged(repo):
    root, git, commit, first, second = repo
    git("switch", "-q", "--detach", first)
    commit("another second")
    with pytest.raises(scan.CannotScan):
        scan.starting_commit(on_main(second), root)


@pytest.mark.parametrize("what", sorted(scan.SCANS))
def test_every_scan_runs_on_a_push_and_strictly_every_morning(what):
    assert re.search(rf"python3 (\.\./)?scripts/security_scan\.py {what}\n", CI)
    assert f"python3 scripts/security_scan.py {what} --all\n" in MORNING


def test_both_workflows_install_the_same_tools():
    pin = re.compile(r'(\w+_(?:VERSION|SHA256)|version): "?([\w.]+)"?\n')
    morning = set(pin.findall(MORNING))
    assert len(morning) == 5  # uv, and Node and Grype with their checksums
    assert morning <= set(pin.findall(CI))


def test_ci_reports_every_failing_test_not_only_the_first():
    commands = CI.replace("\\\n", " ").splitlines()
    runs = [line for line in commands if re.search(r"\bpytest --tb", line)]
    assert len(runs) == 2
    for line in runs:
        assert not re.search(r"\s(-x|--exitfirst|--maxfail)\b", line)


@pytest.mark.parametrize(
    "step",
    ["Audit the Python dependencies for known vulnerabilities", "Dependency audit"],
)
def test_an_audit_runs_whatever_failed_before_it(step):
    """Skipped, what this push brings in would read as already there next time."""
    after = CI.split(f"- name: {step}\n")[1]
    assert after.lstrip().startswith("if: ${{ !cancelled() }}")


def test_the_morning_issue_is_looked_for_by_the_name_github_lists_it_under():
    """`app/github-actions`, the name gh prints, matches nothing in its filter."""
    assert '--author "github-actions[bot]"' in MORNING
    assert "set -euo pipefail" in MORNING
