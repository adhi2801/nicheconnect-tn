"""The restore test's rights in OpenTofu cannot quietly widen (item 90, D-206).

The task that restores and deletes databases is the one place in infra/ that
may remove a database. Read from the .tf files themselves:

- every statement in restore_check.tf, by its Sid, holds exactly its listed
  actions (compared without case, as IAM compares them), resources and
  conditions, and nothing else: no `*` inside an action, no NotAction;
- deleting is granted once, to that task's role, on scratch copies named
  "<name>-restore-check-*" and tagged purpose=restore-check only; making a
  copy needs that name and that tag; no other file grants any RDS action,
  and none anywhere grants `*` or uses NotAction;
- the role has no other policy, inline or managed;
- the task is given only the settings and secrets the app needs to start
  for it, and the app starts in production with exactly those (a real
  process, no .env), loading none of the app's modules.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INFRA = ROOT / "infra" / "modules" / "app"
RESTORE_CHECK = (INFRA / "restore_check.tf").read_text(encoding="utf-8")
COPIES = (
    '"arn:aws:rds:${data.aws_region.current.region}:'
    '${data.aws_caller_identity.current.account_id}:db:${local.name}-restore-check-*"'
)
# Every statement in restore_check.tf: its actions (lower case), resources
# and condition, each exactly. A statement added, removed or widened fails.
STATEMENTS = {
    "RestoreFromThisEnvironmentOnly": (
        {"rds:restoredbinstancetopointintime"},
        ["aws_db_instance.main.arn", "aws_db_subnet_group.main.arn"],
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
# The scheduler's statements in the same file: run this task, pass its roles.
SCHEDULER = [
    (
        {"ecs:runtask"},
        [
            "aws_ecs_task_definition.restore_check.arn_without_revision",
            '"${aws_ecs_task_definition.restore_check.arn_without_revision}:*"',
        ],
    ),
    (
        {"iam:passrole"},
        ["aws_iam_role.execution.arn", "aws_iam_role.restore_check.arn"],
    ),
]
# What Settings refuses to start without in production, and nothing more.
SECRETS = ["DATABASE_URL", "REDIS_URL", "SECRET_KEY", "OTP_HASH_KEY", "SECOND_FACTOR_KEY"]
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
    """Every action an IAM statement or policy document in `text` names, as written."""
    found = []
    for match in re.finditer(r"\b(?:Action|actions)\s*=\s*", text):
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


def container(task: str) -> str:
    definition = resource("aws_ecs_task_definition", task)
    listed = value(definition, "container_definitions")
    assert listed is not None
    return listed


def names(listed: str) -> list[str]:
    return re.findall(r'name = "([A-Z_]+)"', listed)


# --- the rights --------------------------------------------------------------------------


def test_the_copies_are_only_those_named_restore_check():
    assert f"restore_check_copies = {COPIES}" in RESTORE_CHECK


def test_the_task_role_holds_exactly_these_statements_and_no_more():
    policy = resource("aws_iam_role_policy", "restore_check")
    found = statements(policy)
    assert len(found) == len(STATEMENTS)
    seen = set()
    for statement in found:
        sid = (value(statement, "Sid") or "").strip('"')
        assert sid in STATEMENTS, sid
        seen.add(sid)
        wanted_actions, wanted_resources, wanted_condition = STATEMENTS[sid]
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
    assert seen == set(STATEMENTS)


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
    assert len(written) == 7
    for action in written:
        assert "*" not in action, action
    assert not re.search(
        r"NotAction|not_actions|NotResource|not_resources", RESTORE_CHECK
    )


def test_no_other_file_may_touch_a_database_and_nothing_grants_everything():
    deletes = 0
    for name, text in every_tf().items():
        assert not re.search(r"NotAction|not_actions", text), name
        for action in actions(text):
            lowered = action.lower()
            assert lowered != "*" and not lowered.startswith("*"), (name, action)
            if lowered.startswith("rds:"):
                assert name.endswith("restore_check.tf"), (name, action)
                assert "*" not in lowered, (name, action)
            deletes += lowered.startswith("rds:delete")
        assert not re.search(r'"rds:[^"]*\*|"\*:', text, re.IGNORECASE), name
    assert deletes == 1


def test_the_role_has_no_other_policy_inline_or_managed():
    role = resource("aws_iam_role", "restore_check")
    assert value(role, "managed_policy_arns") is None
    assert "inline_policy" not in role
    for name, text in every_tf().items():
        for kind in (
            "aws_iam_role_policy_attachment",
            "aws_iam_policy_attachment",
            "aws_iam_role_policy_attachments_exclusive",
            "aws_iam_role_policies_exclusive",
        ):
            for found in re.finditer(rf'resource "{kind}" "\w+" {{', text):
                block = text[found.end() - 1 : closing(text, found.end() - 1)]
                assert "aws_iam_role.restore_check" not in block, (name, kind)
        attached = re.findall(r"role\s*=\s*aws_iam_role\.restore_check\.\w+", text)
        assert len(attached) == (1 if name.endswith("restore_check.tf") else 0), name


def test_the_task_runs_under_its_own_role_and_the_api_never_holds_these_rights():
    assert "task_role_arn            = aws_iam_role.restore_check.arn" in RESTORE_CHECK
    assert "rds:" not in (INFRA / "compute.tf").read_text(encoding="utf-8")


# --- what the task is given ---------------------------------------------------------------


def test_the_task_is_given_only_what_the_app_needs_to_start_for_it():
    definition = container("restore_check")
    assert names(value(definition, "environment") or "") == ENVIRONMENT
    assert value(definition, "secrets") == "local.restore_check_secrets"
    secrets = re.search(
        r"restore_check_secrets = \[.*contains\((\[[^\]]*\])", RESTORE_CHECK
    )
    assert secrets is not None
    assert [item.strip('"') for item in items(secrets.group(1))] == SECRETS


def test_the_app_starts_in_production_with_only_those_and_loads_no_module(tmp_path):
    """The task's own start, in a process given nothing else: no .env, no other setting."""
    given = {name: "x" for name in ENVIRONMENT} | {
        "ENVIRONMENT": "production",
        "LOG_FORMAT": "json",
        "SENTRY_DSN": "",
        "APP_RELEASE": "abc1234",
        "RESTORE_CHECK_SOURCE_DB": "nicheconnect-production",
        "RESTORE_CHECK_SUBNET_GROUP": "nicheconnect-production",
        "RESTORE_CHECK_SECURITY_GROUP": "sg-0123456789abcdef0",
        "DATABASE_URL": "postgresql+psycopg://nicheconnect_app:x@db.internal:5432/nicheconnect",
        "REDIS_URL": "rediss://cache.internal:6379/0",
        "SECRET_KEY": "s" * 43,
        "OTP_HASH_KEY": "o" * 43,
        "SECOND_FACTOR_KEY": "f" * 43,
    }
    assert set(given) == set(ENVIRONMENT) | set(SECRETS)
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
            "loaded = [m for m in sys.modules if m.startswith('app.modules') or m == 'app.core.jobs']; "
            "print(r.settings.environment, len(loaded))",
        ],
        cwd=tmp_path,
        env=system | given | {"PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert started.returncode == 0, started.stderr[-2000:]
    assert started.stdout.split() == ["production", "0"]


def test_its_three_settings_reach_this_task_only():
    for name, text in every_tf().items():
        if not name.endswith("restore_check.tf"):
            assert "RESTORE_CHECK_" not in text, name
    for setting in ("SOURCE_DB", "SUBNET_GROUP", "SECURITY_GROUP"):
        assert f'name = "RESTORE_CHECK_{setting}"' in RESTORE_CHECK


def test_it_runs_monthly_and_its_results_are_kept_400_days():
    assert 'schedule_expression          = "cron(30 2 1 * ? *)"' in RESTORE_CHECK
    assert 'schedule_expression_timezone = "Asia/Kolkata"' in RESTORE_CHECK
    assert "retention_in_days = 400" in RESTORE_CHECK
    assert (
        'command                = ["python", "-m", "app.db.restore_check"]'
        in RESTORE_CHECK
    )
