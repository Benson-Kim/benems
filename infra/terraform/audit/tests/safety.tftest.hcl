# Checks the rules that must never be lost, with a stand-in for the cloud provider: no account is contacted.
mock_provider "aws" {
  override_during = plan

  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:af-south-1:222222222222:key/00000000-0000-0000-0000-000000000000" }
  }
  mock_resource "aws_backup_vault" {
    defaults = { arn = "arn:aws:backup:af-south-1:222222222222:backup-vault:example" }
  }
}

variables {
  account_id             = "222222222222"
  application_account_id = "111111111111"
}

run "safety_rules" {
  command = plan

  assert {
    condition     = module.audit_worm.lock.mode == "COMPLIANCE" && module.audit_worm.lock.days >= 2562
    error_message = "Audit batches must be locked in Compliance mode for seven years."
  }

  assert {
    condition     = aws_kms_key.audit_signing.customer_master_key_spec == "ECC_NIST_P256" && aws_kms_key.audit_signing.key_usage == "SIGN_VERIFY"
    error_message = "The signing key type must match the one the server signs with."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_kms_key.audit_signing.policy).Statement :
      s.Sid == "AccountAdministration" || try(s.Condition.ArnEquals["aws:PrincipalArn"], []) == ["arn:aws:iam::111111111111:role/benems-production-operations"]
    ])
    error_message = "Only the operations task may sign."
  }
}

run "database_copies" {
  command = plan

  assert {
    condition = (
      aws_backup_vault_lock_configuration.database.changeable_for_days == 3 &&
      aws_backup_vault_lock_configuration.database.min_retention_days >= 35
    )
    error_message = "The vault must be locked in Compliance mode, for at least 35 days a copy."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(aws_backup_vault_policy.database.policy).Statement :
      s.Resource == "arn:aws:backup:af-south-1:222222222222:backup-vault:example" && length(s.Condition.ArnEquals["aws:PrincipalArn"]) == 2
    ])
    error_message = "Only the application's backup roles may copy into this one vault."
  }
}

run "one_key_for_each_kind_of_data" {
  command = plan

  assert {
    condition = alltrue([
      for purpose, roles in {
        audit-batches    = ["operations"]
        restore-controls = ["operations", "web", "release", "drill"]
        database-copies  = []
        } : sort(distinct(flatten([
          for s in jsondecode(aws_kms_key.storage[purpose].policy).Statement : s.Condition.ArnEquals["aws:PrincipalArn"]
          if s.Principal.AWS == "arn:aws:iam::111111111111:root"
      ]))) == sort([for role in roles : "arn:aws:iam::111111111111:role/benems-production-${role}"])
    ])
    error_message = "A role of the application may use only the key of the data it handles."
  }

  assert {
    condition = alltrue(flatten([
      for key in aws_kms_key.storage : [
        for s in jsondecode(key.policy).Statement : can(s.Condition.StringEquals["kms:ViaService"]) if s.Sid != "AccountAdministration"
      ]
    ]))
    error_message = "These keys may be used only through a storage or backup service."
  }
}

run "copies_can_return_for_a_restore" {
  command = plan

  variables {
    return_copies_to_application = true
  }

  assert {
    condition = [
      for s in jsondecode(aws_kms_key.storage["database-copies"].policy).Statement : s.Condition.StringEquals["kms:ViaService"]
      if s.Principal.AWS == "arn:aws:iam::111111111111:root"
      ] == [
      for n in range(2) : ["backup.af-south-1.amazonaws.com", "rds.af-south-1.amazonaws.com"]
    ]
    error_message = "A returned copy may be read only by the backup and database services."
  }
}

run "bucket_rules" {
  command = plan

  assert {
    condition = length(setsubtract(
      ["RefuseReplacingAnObject", "RefuseAWeakerLock", "RefuseGovernanceMode"],
      [for s in jsondecode(module.audit_worm.policy).Statement : s.Sid if s.Effect == "Deny" && s.Principal == "*"],
    )) == 0
    error_message = "Nobody at all may replace a batch or give it a weaker lock."
  }

  assert {
    condition = one([
      for s in jsondecode(module.restore_controls.policy).Statement : s.Condition.Null["s3:if-none-match"]
      if s.Sid == "RefuseReplacingAnObject" && s.Effect == "Deny"
    ]) == "true"
    error_message = "A restore control must not be replaceable."
  }

  assert {
    condition     = !strcontains(module.restore_controls.policy, "s3:PutObjectRetention")
    error_message = "Restore controls take their lock from the bucket, so nobody needs to set one."
  }

  assert {
    condition = alltrue([
      for s in jsondecode(module.audit_worm.policy).Statement : toset(flatten([s.Action])) == toset(["s3:PutObject", "s3:PutObjectRetention"])
      if contains(["RefuseGovernanceMode", "RefuseAWeakerLock"], s.Sid)
    ])
    error_message = "A weaker lock must be refused both with a new batch and on one already stored."
  }
}

run "refuses_controls_that_end_before_the_backups" {
  command = plan

  variables {
    restore_control_lock_days = 40
    backup_retention_days     = 41
  }

  expect_failures = [var.restore_control_lock_days]
}

run "refuses_short_lived_copies" {
  command = plan

  variables {
    backup_retention_days = 34
  }

  expect_failures = [var.backup_retention_days]
}

run "a_longer_lock_reaches_the_application" {
  command = plan

  variables {
    audit_retention_days = 3650
  }

  assert {
    condition     = module.audit_worm.lock.days == 3650 && output.for_application.audit_retention_days == 3650
    error_message = "The application must learn how long the bucket wants each batch locked."
  }
}

run "refuses_a_shorter_lock" {
  command = plan

  variables {
    audit_retention_days = 365
  }

  expect_failures = [var.audit_retention_days]
}

run "refuses_one_account_for_both" {
  command = plan

  variables {
    application_account_id = "222222222222"
  }

  expect_failures = [var.account_id]
}
