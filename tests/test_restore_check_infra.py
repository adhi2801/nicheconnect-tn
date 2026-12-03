"""The restore test's rights in OpenTofu cannot quietly widen (item 90, D-206).

The task that restores and deletes databases is the one place in infra/ that
may remove a database. Read from the .tf files themselves:

- every statement of both roles in restore_check.tf, by its Sid, holds
  exactly its listed actions (compared without case, as IAM compares them),
  resources and conditions, and nothing else: no `*` or `?` inside an
  action, no NotAction;
- deleting is granted twice, once to each role (the monthly test's and the
  sweep's, Adhi, 3 December 2026), on scratch copies named
  "<name>-restore-check-*" and tagged purpose=restore-check only; making a
  copy needs that name and that tag, and the sweep's role cannot; `rds:`
  appears, in any case, in no other .tf file at all (so no action can hide
  in a quoted key or a local), and no file anywhere grants `*` or `?` in an
  action or uses NotAction;
- neither role has another policy, inline or managed;
- the monthly test is given only its own settings and one secret,
  DATABASE_URL (decision C), the sweep the same settings and no secret, and
  each starts in production with exactly those (a real process, no .env),
  never loading the app's settings or any module;
- both runs, the monthly test and the sweep four hours later (decision A),
  are one container with their own command, a 120-second stop timeout;
- the Sentry address is required, so an empty one fails the plan (decision B).
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
INFRA = ROOT / "infra" / "modules" / "app"
RESTORE_CHECK = (INFRA / "restore_check.tf").read_text(encoding="utf-8")
ACCOUNT = "arn:aws:rds:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}"
COPIES = f'"{ACCOUNT}:db:${{local.name}}-restore-check-*"'
# The engine's defaults a restore given neither group is authorised against.
PARAMETER_GROUP = f'"{ACCOUNT}:pg:default.postgres18"'
OPTION_GROUP = f'"{ACCOUNT}:og:default:postgres-18"'
# Every statement in restore_check.tf: its actions (lower case), resources
# and condition, each exactly. A statement added, removed or widened fails.
STATEMENTS = {
    "RestoreFromThisEnvironmentOnly": (
        {"rds:restoredbinstancetopointintime"},
        [
            "aws_db_instance.main.arn",
            "aws_db_subnet_group.main.arn",
            "local.restore_check_parameter_group",
            "local.restore_check_option_group",
        ],
        None,
    ),
    "MakeOnlyTaggedCopies": (
        {"rds:restoredbinstancetopointintime", "rds:addtagstoresource"},
        ["local.restore_check_copies"],
        '{ StringEquals = { "aws:RequestTag/purpose" = "restore-check" }'
        ' "ForAllValues:StringEquals" = { "aws:TagKeys" = ["purpose"] } }',
    ),
    "DescribeDatabases": ({"rds:describedbinstances"}, ['"*"'], None),
    "DeleteOnlyRestoreCheckCopies": (
        {"rds:deletedbinstance"},
        ["local.restore_check_copies"],
        '{ StringEquals = { "rds:db-tag/purpose" = "restore-check" } }',
    ),
}
# The sweep-only run's role (Adhi, 3 December 2026): list, and delete a
# tagged copy; nothing that makes or restores one.
SWEEP_STATEMENTS = {
    "DescribeDatabases": STATEMENTS["DescribeDatabases"],
    "DeleteOnlyRestoreCheckCopies": STATEMENTS["DeleteOnlyRestoreCheckCopies"],
}
POLICIES = {"restore_check": STATEMENTS, "restore_check_sweep": SWEEP_STATEMENTS}
# The scheduler's statements in the same file: run this task, pass its roles.
SCHEDULER = [
    (
        {"ecs:runtask"},
        [
            "aws_ecs_task_definition.restore_check.arn_without_revision",
            '"${aws_ecs_task_definition.restore_check.arn_without_revision}:*"',
            "aws_ecs_task_definition.restore_check_sweep.arn_without_revision",
            '"${aws_ecs_task_definition.restore_check_sweep.arn_without_revision}:*"',
        ],
    ),
    (
        {"iam:passrole"},
        [
            "aws_iam_role.execution.arn",
            "aws_iam_role.restore_check.arn",
            "aws_iam_role.restore_check_sweep.arn",
        ],
    ),
]
# The one secret the monthly test's settings read (decision C); the sweep
# is given none.
SECRETS = ["DATABASE_URL"]
ENVIRONMENT = [
    "ENVIRONMENT",
    "LOG_FORMAT",
    "SENTRY_DSN",
    "APP_RELEASE",
    "RESTORE_CHECK_SOURCE_DB",
    "RESTORE_CHECK_SUBNET_GROUP",
    "RESTORE_CHECK_SECURITY_GROUP",
]


# --- reading HCL just far enough --------------------------------------------------------


def closing(text: str, start: int) -> int:
    """The index just past the bracket that closes the one at `start`, strings skipped."""
    pairs = {"[": "]", "{": "}", "(": ")"}
    stack = [pairs[text[start]]]
    index = start + 1
    while stack:
        char = text[index]
        if char == '"':
            index = text.index('"', index + 1)
        elif char in pairs:
            stack.append(pairs[char])
        elif char in "]})":
            assert char == stack.pop(), text[start:index]
        index += 1
    return index


def resource(kind: str, name: str, text: str = RESTORE_CHECK) -> str:
    found = re.search(rf'resource "{kind}" "{name}" {{', text)
    assert found is not None, (kind, name)
    return text[found.end() - 1 : closing(text, found.end() - 1)]


def value(block: str, key: str) -> str | None:
    """The text of `key = <value>` at the top level of a block: a bracketed value whole."""
    found = re.search(rf'^\s*"?{re.escape(key)}"?\s*=\s*', block, re.MULTILINE)
    if found is None:
        return None
    start = found.end()
    if block[start] in "[{":
        return block[start : closing(block, start)]
    if call := re.match(r"\w+\(", block[start:]):
        opening = start + call.end() - 1
        return block[opening + 1 : closing(block, opening) - 1]
    return block[start : block.index("\n", start)].strip()


def items(listed: str) -> list[str]:
    """The entries of a one-level list, `[a, "b", c]`."""
    assert listed.startswith("[") and listed.endswith("]"), listed
    return [part.strip() for part in listed[1:-1].split(",") if part.strip()]


def flat(text: str) -> str:
    return " ".join(text.replace("\n", " ").split())


def statements(policy: str) -> list[str]:
    """Each `{ ... }` in a policy's `Statement = [ ... ]`, comments removed."""
    listed = value(policy, "Statement")
    assert listed is not None, policy
    body = re.sub(r"#[^\n]*", "", listed[1:-1])
    found = []
    index = 0
    while (start := body.find("{", index)) != -1:
        end = closing(body, start)
        found.append(body[start:end])
        index = end
    return found


def keys(statement: str) -> set[str]:
    inner = statement[1:-1]
    found: set[str] = set()
    depth = 0
    for line in inner.splitlines():
        if depth == 0 and (match := re.match(r'\s*"?([A-Za-z:]+)"?\s*=', line)):
            found.add(match.group(1))
        depth += line.count("{") + line.count("[") - line.count("}") - line.count("]")
    return found


def actions(text: str) -> list[str]:
    """Every action an IAM statement or policy document in `text` names, as written.

    The key may be quoted (`"Action" = ...`) and written with `=` or `:`, as
    HCL allows both in an object.
    """
    found = []
    for match in re.finditer(r"\b(?:Action|actions)\"?\s*[=:]\s*", text):
        start = match.end()
        if text[start] == "[":
            found += [
                item.strip('"') for item in items(text[start : closing(text, start)])
            ]
        else:
            found.append(text[start : text.index("\n", start)].strip().strip('"'))
    return found


def every_tf() -> dict[str, str]:
    found = {
        str(path.relative_to(ROOT)): path.read_text(encoding="utf-8")
        for path in (ROOT / "infra").rglob("*.tf")
    }
    assert len(found) >= 10
    return found


def locals_block() -> str:
    found = re.search(r"^locals \{", RESTORE_CHECK, re.MULTILINE)
    assert found is not None
    return RESTORE_CHECK[found.end() - 1 : closing(RESTORE_CHECK, found.end() - 1)]


def container() -> str:
    """The one container both task definitions run (`local.restore_check_container`)."""
    listed = value(locals_block(), "restore_check_container")
    assert listed is not None
    return listed


def names(listed: str) -> list[str]:
    return re.findall(r'name = "([A-Z_]+)"', listed)


# --- the rights --------------------------------------------------------------------------


def test_the_copies_are_only_those_named_restore_check():
    assert f"restore_check_copies = {COPIES}" in RESTORE_CHECK


def test_the_restore_may_use_only_the_engine_s_default_groups():
    block = locals_block()
    assert value(block, "restore_check_parameter_group") == PARAMETER_GROUP
    assert value(block, "restore_check_option_group") == OPTION_GROUP


@pytest.mark.parametrize("role", sorted(POLICIES))
def test_each_task_role_holds_exactly_its_statements_and_no_more(role):
    wanted = POLICIES[role]
    policy = resource("aws_iam_role_policy", role)
    assert value(policy, "role") == f"aws_iam_role.{role}.id"
    found = statements(policy)
    assert len(found) == len(wanted)
    seen = set()
    for statement in found:
        sid = (value(statement, "Sid") or "").strip('"')
        assert sid in wanted, sid
        seen.add(sid)
        wanted_actions, wanted_resources, wanted_condition = wanted[sid]
        assert keys(statement) <= {"Sid", "Effect", "Action", "Resource", "Condition"}, (
            sid
        )
        assert value(statement, "Effect") == '"Allow"', sid
        written = actions(statement)
        assert len(written) == len(wanted_actions), sid
        assert {action.lower() for action in written} == wanted_actions, sid
        assert items(value(statement, "Resource") or "[]") == wanted_resources, sid
        condition = value(statement, "Condition")
        assert (None if condition is None else flat(condition)) == wanted_condition, sid
    assert seen == set(wanted)


def test_the_sweep_s_role_can_make_nothing():
    policy = resource("aws_iam_role_policy", "restore_check_sweep")
    assert {action.lower() for action in actions(policy)} == {
        "rds:describedbinstances",
        "rds:deletedbinstance",
    }


def test_the_scheduler_may_only_run_this_task_and_pass_its_roles():
    policy = resource("aws_iam_role_policy", "scheduler_run_restore_check")
    found = statements(policy)
    assert len(found) == len(SCHEDULER)
    for statement, (wanted_actions, wanted_resources) in zip(
        found, SCHEDULER, strict=True
    ):
        assert keys(statement) == {"Effect", "Action", "Resource"}
        assert value(statement, "Effect") == '"Allow"'
        assert {action.lower() for action in actions(statement)} == wanted_actions
        assert items(value(statement, "Resource") or "[]") == wanted_resources


def test_no_action_in_this_file_has_a_wildcard_and_none_is_negated():
    written = actions(RESTORE_CHECK)
    assert len(written) == 9
    for action in written:
        assert "*" not in action and "?" not in action, action
    assert not re.search(
        r"NotAction|not_actions|NotResource|not_resources", RESTORE_CHECK
    )


def faults(name: str, text: str) -> list[str]:
    """What no .tf file may hold, by its name, beyond restore_check.tf's own statements.

    Read from the text, not only from the actions found, so an RDS action
    written under a quoted key, in a local, or anywhere else is still seen:
    `rds:` in any case anywhere outside restore_check.tf; an action-shaped
    string with IAM's `*` or `?` wildcard on its service or its name; and
    NotAction.
    """
    found = []
    if re.search(r"NotAction|not_actions", text):
        found.append("NotAction")
    if not name.endswith("restore_check.tf") and re.search(
        r"\brds:", text, re.IGNORECASE
    ):
        found.append("rds: outside restore_check.tf")
    for action in actions(text):
        lowered = action.lower()
        on_rds = lowered.startswith("rds:")
        if lowered.startswith("*") or "?" in action or (on_rds and "*" in action):
            found.append(f"wildcard action {action}")
    for shaped in re.findall(r'"([A-Za-z0-9*?-]+:[A-Za-z0-9*?]*)"', text):
        service, _, verb = shaped.lower().partition(":")
        if "?" in shaped or (service in {"*", "rds"} and "*" in verb):
            found.append(f"wildcard action {shaped}")
    return found


@pytest.mark.parametrize(
    ("name", "text", "fault"),
    [
        # An RDS action under a quoted key, written with `:` as HCL allows.
        ("x/other.tf", '{ "Action": ["rds:DeleteDBInstance"] }', "rds: outside"),
        ("x/other.tf", '{ "Action" = ["RDS:DeleteDBInstance"] }', "rds: outside"),
        # An RDS action in a local, named nowhere as an action.
        ("x/other.tf", 'locals { deletes = ["Rds:DeleteDBInstance"] }', "rds: outside"),
        # IAM's `?` wildcard, in restore_check.tf itself and elsewhere.
        ("x/restore_check.tf", 'Action = ["rds:Delete?BInstance"]', "wildcard"),
        ("x/other.tf", 'Action = ["s3:GetObjec?"]', "wildcard"),
        ("x/restore_check.tf", 'Action = ["rds:Delete*"]', "wildcard"),
        ("x/other.tf", 'Action = ["*"]', "wildcard"),
        ("x/other.tf", 'NotAction = ["s3:GetObject"]', "NotAction"),
    ],
)
def test_the_guard_sees_an_action_however_it_is_written(name, text, fault):
    assert any(found.startswith(fault) for found in faults(name, text)), faults(
        name, text
    )


def test_no_other_file_may_touch_a_database_and_nothing_grants_everything():
    deletes = 0
    for name, text in every_tf().items():
        assert faults(name, text) == [], name
        for action in actions(text):
            deletes += action.lower().startswith("rds:delete")
    # One for the monthly test's own copy, one for the sweep's leftovers.
    assert deletes == 2


@pytest.mark.parametrize("role", sorted(POLICIES))
def test_neither_role_has_another_policy_inline_or_managed(role):
    block = resource("aws_iam_role", role)
    assert value(block, "managed_policy_arns") is None
    assert "inline_policy" not in block
    for name, text in every_tf().items():
        for kind in (
            "aws_iam_role_policy_attachment",
            "aws_iam_policy_attachment",
            "aws_iam_role_policy_attachments_exclusive",
            "aws_iam_role_policies_exclusive",
        ):
            for found in re.finditer(rf'resource "{kind}" "\w+" {{', text):
                attachment = text[found.end() - 1 : closing(text, found.end() - 1)]
                assert f"aws_iam_role.{role}." not in attachment, (name, kind)
        attached = re.findall(rf"role\s*=\s*aws_iam_role\.{role}\.\w+", text)
        assert len(attached) == (1 if name.endswith("restore_check.tf") else 0), name


def test_each_task_runs_under_its_own_role_and_the_api_never_holds_these_rights():
    roles = {
        "restore_check": "aws_iam_role.restore_check.arn",
        "restore_check_sweep": "aws_iam_role.restore_check_sweep.arn",
    }
    for task, role in roles.items():
        definition = resource("aws_ecs_task_definition", task)
        assert value(definition, "task_role_arn") == role, task
    assert "rds:" not in (INFRA / "compute.tf").read_text(encoding="utf-8")


# --- what the task is given ---------------------------------------------------------------


def test_each_task_is_given_only_what_its_own_settings_read():
    definition = container()
    assert names(value(definition, "environment") or "") == ENVIRONMENT
    # The shared container holds no secret: only the restore's adds one.
    assert value(definition, "secrets") is None
    restore = resource("aws_ecs_task_definition", "restore_check")
    sweep = resource("aws_ecs_task_definition", "restore_check_sweep")
    assert "secrets = local.restore_check_secrets" in restore
    assert "secrets" not in sweep and "DATABASE_URL" not in sweep
    secrets = re.search(
        r"restore_check_secrets = \[.*contains\((\[[^\]]*\])", RESTORE_CHECK
    )
    assert secrets is not None
    assert [item.strip('"') for item in items(secrets.group(1))] == SECRETS


@pytest.mark.parametrize("mode", ["restore", "sweep"])
def test_each_task_starts_in_production_with_only_those_and_loads_no_app_settings(
    tmp_path, mode
):
    """The task's own start, in a process given nothing else: no .env, no key, no Valkey.

    The sweep is given no DATABASE_URL at all, and still starts.
    """
    given = {
        "ENVIRONMENT": "production",
        "LOG_FORMAT": "json",
        "SENTRY_DSN": "https://0123456789abcdef0123456789abcdef@o1.ingest.sentry.io/1",
        "APP_RELEASE": "abc1234",
        "RESTORE_CHECK_SOURCE_DB": "nicheconnect-production",
        "RESTORE_CHECK_SUBNET_GROUP": "nicheconnect-production",
        "RESTORE_CHECK_SECURITY_GROUP": "sg-0123456789abcdef0",
        "DATABASE_URL": "postgresql+psycopg://nicheconnect_app:x@db.internal:5432/nicheconnect",
    }
    assert set(given) == set(ENVIRONMENT) | set(SECRETS)
    if mode == "sweep":
        del given["DATABASE_URL"]
    system = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "PATH", "TEMP", "TMP"}
    }
    started = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, app.db.restore_check as r; "
            "c = r.RestoreCheckSettings(); "
            "loaded = [m for m in sys.modules if m.startswith('app.modules')"
            " or m in ('app.core.jobs', 'app.core.config', 'app.db.session')]; "
            "print(c.environment, c.restore_check_source_db, len(loaded),"
            " c.database_url is None)",
        ],
        cwd=tmp_path,
        env=system | given | {"PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert started.returncode == 0, started.stderr[-2000:]
    assert started.stdout.split() == [
        "production",
        "nicheconnect-production",
        "0",
        str(mode == "sweep"),
    ]


def test_its_three_settings_reach_this_task_only():
    for name, text in every_tf().items():
        if not name.endswith("restore_check.tf"):
            assert "RESTORE_CHECK_" not in text, name
    for setting in ("SOURCE_DB", "SUBNET_GROUP", "SECURITY_GROUP"):
        assert f'name = "RESTORE_CHECK_{setting}"' in RESTORE_CHECK


def test_it_runs_monthly_and_its_results_are_kept_400_days():
    schedule = resource("aws_scheduler_schedule", "restore_check")
    assert value(schedule, "schedule_expression") == '"cron(30 2 1 * ? *)"'
    assert (value(schedule, "schedule_expression_timezone") or "").startswith(
        '"Asia/Kolkata"'
    )
    assert "aws_ecs_task_definition.restore_check.arn" in schedule
    assert "retention_in_days = 400" in RESTORE_CHECK


def test_the_sweep_runs_four_hours_later_as_the_same_container_with_its_own_command():
    schedule = resource("aws_scheduler_schedule", "restore_check_sweep")
    assert value(schedule, "schedule_expression") == '"cron(30 6 1 * ? *)"'
    assert (value(schedule, "schedule_expression_timezone") or "").startswith(
        '"Asia/Kolkata"'
    )
    assert "aws_ecs_task_definition.restore_check_sweep.arn" in schedule
    commands = {
        "restore_check": '["python", "-m", "app.db.restore_check"]',
        "restore_check_sweep": '["python", "-m", "app.db.restore_check", "--sweep-only"]',
    }
    for task, command in commands.items():
        definition = resource("aws_ecs_task_definition", task)
        assert value(definition, "task_role_arn") == f"aws_iam_role.{task}.arn"
        listed = value(definition, "container_definitions") or ""
        assert "merge(local.restore_check_container," in listed, task
        assert flat(listed).endswith(f"command = {command} }})]"), task


def test_ecs_gives_the_stopped_task_120_seconds_to_delete_its_copy():
    assert value(container(), "stopTimeout") == "120"


def test_an_empty_sentry_address_fails_the_plan():
    """Decision B: this module builds only staging and production, where it is required."""
    variables = (INFRA / "variables.tf").read_text(encoding="utf-8")
    block = re.search(r'variable "sentry_dsn" \{', variables)
    assert block is not None
    text = variables[block.end() - 1 : closing(variables, block.end() - 1)]
    assert value(text, "default") is None
    validation = re.search(r"validation \{", text)
    assert validation is not None
    rule = text[validation.end() - 1 : closing(text, validation.end() - 1)]
    assert (
        'condition     = can(regex("^https://[0-9a-f]{32}@[a-z0-9.-]+/[0-9]+$",'
        " var.sentry_dsn))"
    ) in rule


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_neither_environment_gives_the_sentry_address_a_default(environment):
    """Decision B: a plan without `-var sentry_dsn=...` is refused, never run with ""."""
    main = (ROOT / "infra" / "envs" / environment / "main.tf").read_text(encoding="utf-8")
    block = re.search(r'variable "sentry_dsn" \{', main)
    assert block is not None
    text = main[block.end() - 1 : closing(main, block.end() - 1)]
    assert value(text, "type") == "string"
    assert value(text, "default") is None
    assert "sentry_dsn                   = var.sentry_dsn" in main
