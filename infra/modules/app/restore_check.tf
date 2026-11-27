# The monthly restore test (item 90, D-206; app/db/restore_check.py): on the
# 1st of each month at 02:30 in Tamil Nadu, just after the backup window,
# restore this environment's database into a scratch copy, check it as the
# app's own login, record the recovery time and loss against D-168, and
# delete the copy.
#
# Its own task role, because it alone may make and delete databases, and
# only these: restore from this environment's database, read any database's
# description, make a copy only named "<name>-restore-check-*" and tagged
# purpose=restore-check, and delete only a copy with that name and that tag.
# The API's task role holds none of this, so the internet-facing process can
# never delete a database. tests/test_restore_check_infra.py holds every
# statement's whole action list, its resources and its conditions.

data "aws_caller_identity" "current" {}

locals {
  # Every scratch copy, and nothing else (app/db/restore_copy.py names them).
  restore_check_copies = "arn:aws:rds:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:db:${local.name}-restore-check-*"

  # The secrets app/core/config.py's Settings cannot start without, and no
  # others: no WhatsApp, Claude, Meta or Google key, no token key.
  restore_check_secrets = [for secret in local.secrets : secret if contains(["DATABASE_URL", "REDIS_URL", "SECRET_KEY", "OTP_HASH_KEY", "SECOND_FACTOR_KEY"], secret.name)]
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
        # The restore reads this environment's database and its subnet
        # group, and no other database.
        Sid      = "RestoreFromThisEnvironmentOnly"
        Effect   = "Allow"
        Action   = ["rds:RestoreDBInstanceToPointInTime"]
        Resource = [aws_db_instance.main.arn, aws_db_subnet_group.main.arn]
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

  container_definitions = jsonencode([{
    name                   = "restore-check"
    image                  = local.image["api"]
    essential              = true
    readonlyRootFilesystem = true
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp" }]
    command                = ["python", "-m", "app.db.restore_check"]
    # Only what the app's settings need to start in production for this
    # task (security.md section 9, least privilege): its three settings,
    # which reach this task alone; no feature switches, so none of the
    # keys a switched-on feature would demand; and of the secrets, the five
    # Settings refuses to start without. It connects with the app's own
    # login (DATABASE_URL), to production and to the copy, which carries
    # the same login.
    environment = [
      { name = "ENVIRONMENT", value = var.environment },
      { name = "LOG_FORMAT", value = "json" },
      { name = "SENTRY_DSN", value = var.sentry_dsn },
      { name = "APP_RELEASE", value = var.image_tag },
      { name = "RESTORE_CHECK_SOURCE_DB", value = aws_db_instance.main.identifier },
      { name = "RESTORE_CHECK_SUBNET_GROUP", value = aws_db_subnet_group.main.name },
      { name = "RESTORE_CHECK_SECURITY_GROUP", value = aws_security_group.database.id },
    ]
    secrets = local.restore_check_secrets
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.restore_check.name
        awslogs-region        = data.aws_region.current.region
        awslogs-stream-prefix = "restore-check"
      }
    }
  }])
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
        Resource = [aws_ecs_task_definition.restore_check.arn_without_revision, "${aws_ecs_task_definition.restore_check.arn_without_revision}:*"]
      },
      {
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = [aws_iam_role.execution.arn, aws_iam_role.restore_check.arn]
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
