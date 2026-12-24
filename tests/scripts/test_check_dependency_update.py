"""The one-command check for a dependency update (D-239).

Its promise is that it runs exactly what CI runs. So the tests read the real
`ci.yml`: if a step it relies on is renamed or reshaped, they fail here,
before anyone trusts a check that silently stopped checking.
"""

import subprocess

import pytest

from scripts import check_dependency_update as check

WORKFLOW = check.CI.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", check.CI_STEPS)
def test_every_step_it_runs_is_read_from_ci_as_it_is_today(name):
    step = check.ci_step(name, WORKFLOW)
    assert step.run.strip()
    assert "\n" not in step.name


def test_the_audit_it_runs_is_cis_own_scan():
    audit = check.ci_step(check.CI_STEPS[0], WORKFLOW)
    assert audit.run == "python3 scripts/security_scan.py python"


@pytest.mark.parametrize("indicator", ["|", "|-", "|+", ">", ">-"])
def test_every_block_form_is_read_as_a_block(indicator):
    workflow = (
        f"    steps:\n      - name: B\n        run: {indicator}\n          echo one\n"
    )
    assert check.ci_step("B", workflow).run == "echo one"


def test_the_licence_list_comes_with_the_licence_step():
    step = check.ci_step("Check dependency licences", WORKFLOW)
    assert "pip-licenses" in step.run
    assert "Apache-2.0" in step.env["ALLOWED"]
    assert "MIT" in step.env["ALLOWED"].split(";")


def test_only_the_interpreter_path_is_changed_for_this_machine(monkeypatch):
    # A path of its own: on CI the real one ends in the very words replaced.
    monkeypatch.setattr(check.sys, "executable", "/here/python")
    step = check.ci_step("Check dependency licences", WORKFLOW)
    assert ".venv/bin/python" in step.run
    assert check.local_command(step) == step.run.replace(
        ".venv/bin/python", "/here/python"
    )


def test_the_image_gate_is_cis_own():
    assert f"run: python3 {check.IMAGE_GATE}\n" in WORKFLOW


def test_ci_python3_is_this_interpreter_here():
    """On Windows `python3` can be the Store's stub, which runs nothing."""
    audit = check.ci_step(check.CI_STEPS[0], WORKFLOW)
    assert check.local_command(audit) == (
        f'"{check.Path(check.sys.executable).as_posix()}" scripts/security_scan.py python'
    )


def test_a_step_that_is_not_in_ci_is_an_error_not_a_skip():
    with pytest.raises(LookupError, match="no step named"):
        check.ci_step("Audit nothing at all", WORKFLOW)


def test_a_step_with_no_command_is_an_error_not_a_skip():
    workflow = (
        "jobs:\n  test:\n    steps:\n      - name: Empty\n        env:\n          A: b\n"
    )
    with pytest.raises(LookupError, match="has no 'run'"):
        check.ci_step("Empty", workflow)


def test_a_single_line_run_and_a_block_run_both_read():
    workflow = (
        "    steps:\n"
        "      - name: One\n"
        "        run: echo one\n"
        "      - name: Two\n"
        "        env:\n"
        '          X: "y z"\n'
        "        run: |\n"
        "          echo two\n"
        "          echo three\n"
        "      - name: After\n"
        "        run: echo after\n"
    )
    assert check.ci_step("One", workflow).run == "echo one"
    two = check.ci_step("Two", workflow)
    assert two.run == "echo two\necho three"
    assert two.env == {"X": "y z"}


def test_the_summary_fails_when_any_step_fails(monkeypatch):
    outcomes = iter([True, False, True])
    monkeypatch.setattr(check, "run", lambda *a, **k: next(outcomes))
    assert check.main(["--skip-suite"]) == 1


def test_the_summary_passes_only_when_every_step_ran_and_passed(monkeypatch):
    monkeypatch.setattr(check, "run", lambda *a, **k: True)
    assert check.main(["--skip-suite"]) == 0


def test_it_runs_from_the_command_line():
    result = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
        [check.sys.executable, "-m", "scripts.check_dependency_update", "--help"],
        cwd=check.ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--skip-suite" in result.stdout
