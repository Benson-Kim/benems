# Empty containers: an operator sets each value by hand, so none is ever in this code or its state.
locals {
  secrets = {
    "secret-key"            = "Signs sessions and trap identifiers"
    "mfa-encryption-key"    = "Encrypts authenticator secrets; newest key first"
    "outbox-encryption-key" = "Encrypts invitation tokens until they are emailed; newest key first, none shared with the other list"
    "source-key-digest-key" = "Keys the digests that recognise imported records; newest key first, and no old one is ever removed"
    "database-url"          = "Connection of benems_runtime"
    "database-url-migrator" = "Connection of benems_migrator"
    "database-url-drill"    = "Connection of benems_runtime to a restored copy of the database"
  }
  runtime_secrets = {
    BENEMS_SECRET_KEY     = "secret-key"
    MFA_ENCRYPTION_KEY    = "mfa-encryption-key"
    OUTBOX_ENCRYPTION_KEY = "outbox-encryption-key"
    SOURCE_KEY_DIGEST_KEY = "source-key-digest-key"
    DATABASE_URL          = "database-url"
  }
  task_secrets = {
    for role in local.task_roles : role => merge(local.runtime_secrets, {
      DATABASE_URL = lookup({ migrator = "database-url-migrator", drill = "database-url-drill" }, role, "database-url")
    })
  }
}

resource "aws_secretsmanager_secret" "this" {
  #checkov:skip=CKV2_AWS_57:Changing one needs a step in the server or the database first; see infra/README.md.
  for_each = local.secrets

  name                    = "${local.name}/${each.key}"
  description             = each.value
  kms_key_id              = aws_kms_key.this["operations"].arn
  recovery_window_in_days = 30
}
