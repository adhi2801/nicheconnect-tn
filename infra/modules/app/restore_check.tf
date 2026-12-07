# The monthly restore test (item 90, D-206; app/db/restore_check.py): on the
# 1st of each month at 02:30 in Tamil Nadu, just after the backup window,
# restore this environment's database into a scratch copy, check it as the
# app's own login, record the recovery time and loss against D-168, and
# delete the copy. Four hours later the same task runs again with
# --sweep-only (decision A), deleting any copy still standing by its name
# and tag: two task definitions of one container, so the sweep's command is
# its own and never depends on an override reaching the task.
#
# Its own task role, because it alone may make and delete databases, and
# only these: restore from this environment's database, read any database's
# description, make a copy only named "<name>-restore-check-*" and tagged
# purpose=restore-check, and delete only a copy with that name and that tag.
# The sweep-only run has a narrower role of its own (Adhi, 3 December 2026):
# describe, and delete a tagged copy, nothing that makes one; and it is given
# no DATABASE_URL, since it never connects to a database. The API's task role
# holds none of this, so the internet-facing process can never delete a
# database. tests/test_restore_check_infra.py holds every statement's whole
# action list, its resources and its conditions, for both roles.

data "aws_caller_identity" "current" {}

locals {
  # Every scratch copy, and nothing else (app/db/restore_copy.py names them).
  restore_check_copies = "arn:aws:rds:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:db:${local.name}-restore-check-*"

  # The engine's default parameter and option groups, which a restore given
  # neither uses, and which RestoreDBInstanceToPointInTime is authorised
  # against. PostgreSQL 18 (data.tf, allow_major_version_upgrade = false): a
  # major upgrade changes both names here.
  restore_check_parameter_group = "arn:aws:rds:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:pg:default.postgres18"
  restore_check_option_group    = "arn:aws:rds:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:og:default:postgres-18"

  # The one secret the monthly restore reads (decision C): the app's own
  # login, used read-only on production and then on the copy. None of the
  # API's keys and no Valkey address: app/db/restore_settings.py never asks
  # for them. The sweep-only run is given none at all.
  restore_check_secrets = [for secret in local.secrets : secret if contains(["DATABASE_URL"], secret.name)]

  # The one container both runs use; each task definition adds its command,
  # and only the restore's adds the secret.
  restore_check_container = {
    name                   = "restore-check"
    image                  = local.image["api"]
    essential              = true
    readonlyRootFilesystem = true
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp" }]
    # ECS's SIGKILL comes this long after its SIGTERM; the run deletes its
    # copy within 90 of these seconds (STOP_GRACE) and still writes its line.
    stopTimeout = 120
    # Only what the task's own settings read (app/db/restore_settings.py;
    # security.md section 9, least privilege): its three settings, which
    # reach this task alone; DATABASE_URL is added by the restore's task
    # definition only.
    environment = [
      { name = "ENVIRONMENT", value = var.environment },
      { name = "LOG_FORMAT", value = "json" },
      { name = "SENTRY_DSN", value = var.sentry_dsn },
      { name = "APP_RELEASE", value = var.image_tag },
      { name = "RESTORE_CHECK_SOURCE_DB", value = aws_db_instance.main.identifier },
      { name = "RESTORE_CHECK_SUBNET_GROUP", value = aws_db_subnet_group.main.name },
      { name = "RESTORE_CHECK_SECURITY_GROUP", value = aws_security_group.database.id },
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.restore_check.name
        awslogs-region        = data.aws_region.current.region
        awslogs-stream-prefix = "restore-check"
      }
    }
  }
}

resource "aws_cloudwatch_log_group" "restore_check" {
  # The result line of every run, kept past a year so each month can be
  # read against the last (D-168's targets, written down monthly).
  name              = "/nicheconnect/${var.environment}/restore-check"
  retention_in_days = 400
}

resource "aws_iam_role" "restore_check" {
  name               = "${local.name}-restore-check"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role_policy" "restore_check" {
  name = "restore-check-copies"
  role = aws_iam_role.restore_check.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # The restore reads this environment's database, its subnet group
        # and the engine's default parameter and option groups, and no
        # other database.
        Sid      = "RestoreFromThisEnvironmentOnly"
        Effect   = "Allow"
        Action   = ["rds:RestoreDBInstanceToPointInTime"]
        Resource = [aws_db_instance.main.arn, aws_db_subnet_group.main.arn, local.restore_check_parameter_group, local.restore_check_option_group]
      },
      {
        # The copy it makes: only with a copy's name, and only tagged
        # purpose=restore-check as it is made (tagging on create needs
        # AddTagsToResource on the new copy), with no other tag.
        Sid      = "MakeOnlyTaggedCopies"
        Effect   = "Allow"
        Action   = ["rds:RestoreDBInstanceToPointInTime", "rds:AddTagsToResource"]
        Resource = [local.restore_check_copies]
        Condition = {
          StringEquals                = { "aws:RequestTag/purpose" = "restore-check" }
          "ForAllValues:StringEquals" = { "aws:TagKeys" = ["purpose"] }
        }
      },
      {
        # Reading the source's window and the copy's state, and listing
        # what an earlier run left behind. Describe has no write effect.
        Sid      = "DescribeDatabases"
        Effect   = "Allow"
        Action   = ["rds:DescribeDBInstances"]
        Resource = ["*"]
      },
      {
        # The one right that removes anything: a scratch copy, by its name
        # and its tag, never the source (tests/test_restore_check_infra.py
        # fails if this widens).
        Sid      = "DeleteOnlyRestoreCheckCopies"
        Effect   = "Allow"
        Action   = ["rds:DeleteDBInstance"]
        Resource = [local.restore_check_copies]
        Condition = {
          StringEquals = { "rds:db-tag/purpose" = "restore-check" }
        }
      },
    ]
  })
}

resource "aws_iam_role" "restore_check_sweep" {
  name               = "${local.name}-restore-check-sweep"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

resource "aws_iam_role_policy" "restore_check_sweep" {
  name = "restore-check-sweep"
  role = aws_iam_role.restore_check_sweep.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Listing what an earlier run left behind. Describe has no write
        # effect.
        Sid      = "DescribeDatabases"
        Effect   = "Allow"
        Action   = ["rds:DescribeDBInstances"]
        Resource = ["*"]
      },
      {
        # Deleting a leftover: a scratch copy, by its name and its tag,
        # never the source, and nothing that makes a copy.
        Sid      = "DeleteOnlyRestoreCheckCopies"
        Effect   = "Allow"
        Action   = ["rds:DeleteDBInstance"]
        Resource = [local.restore_check_copies]
        Condition = {
          StringEquals = { "rds:db-tag/purpose" = "restore-check" }
        }
      },
    ]
  })
}

resource "aws_ecs_task_definition" "restore_check" {
  family                   = "${local.name}-restore-check"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.restore_check.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([merge(local.restore_check_container, {
    secrets = local.restore_check_secrets
    command = ["python", "-m", "app.db.restore_check"]
  })])
}

resource "aws_ecs_task_definition" "restore_check_sweep" {
  family                   = "${local.name}-restore-check-sweep"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.restore_check_sweep.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "tmp"
  }

  container_definitions = jsonencode([merge(local.restore_check_container, {
    command = ["python", "-m", "app.db.restore_check", "--sweep-only"]
  })])
}

resource "aws_iam_role_policy" "scheduler_run_restore_check" {
  name = "run-restore-check-task"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecs:RunTask"]
        Resource = [aws_ecs_task_definition.restore_check.arn_without_revision, "${aws_ecs_task_definition.restore_check.arn_without_revision}:*", aws_ecs_task_definition.restore_check_sweep.arn_without_revision, "${aws_ecs_task_definition.restore_check_sweep.arn_without_revision}:*"]
      },
      {
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = [aws_iam_role.execution.arn, aws_iam_role.restore_check.arn, aws_iam_role.restore_check_sweep.arn]
      },
    ]
  })
}

resource "aws_scheduler_schedule" "restore_check" {
  name                         = "${local.name}-restore-check"
  description                  = "Restore the database into a scratch copy, check it, delete it (item 90)"
  schedule_expression          = "cron(30 2 1 * ? *)"
  schedule_expression_timezone = "Asia/Kolkata" # 02:30 on the 1st, in Tamil Nadu
  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_ecs_cluster.main.arn
    role_arn = aws_iam_role.scheduler.arn
    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.restore_check.arn
      launch_type         = "FARGATE"
      network_configuration {
        subnets          = local.network.subnets
        security_groups  = local.network.security_groups
        assign_public_ip = local.network.assign_public_ip
      }
    }
    retry_policy {
      maximum_retry_attempts = 2
    }
  }
}

resource "aws_scheduler_schedule" "restore_check_sweep" {
  name                         = "${local.name}-restore-check-sweep"
  description                  = "Delete any restore-check copy still standing, by name and tag (item 90, decision A)"
  schedule_expression          = "cron(30 6 1 * ? *)"
  schedule_expression_timezone = "Asia/Kolkata" # 06:30 on the 1st, four hours after the restore test
  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_ecs_cluster.main.arn
    role_arn = aws_iam_role.scheduler.arn
    ecs_parameters {
      task_definition_arn = aws_ecs_task_definition.restore_check_sweep.arn
      launch_type         = "FARGATE"
      network_configuration {
        subnets          = local.network.subnets
        security_groups  = local.network.security_groups
        assign_public_ip = local.network.assign_public_ip
      }
    }
    retry_policy {
      maximum_retry_attempts = 2
    }
  }
}
