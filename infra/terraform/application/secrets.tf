# Empty containers: an operator sets each value by hand, so none is ever in this code or its state.
locals {
  secrets = merge(local.media_secret_names, {
    "secret-key"            = "Signs sessions and trap identifiers"
    "mfa-encryption-key"    = "Encrypts authenticator secrets; newest key first"
    "outbox-encryption-key" = "Encrypts invitation tokens until they are emailed; newest key first, none shared with the other list"
    "source-key-digest-key" = "Keys the digests that recognise imported records; newest key first, and no old one is ever removed"
    "chat-franking-keys"    = "Proves which chat messages passed through the server, as number:key; no old one is ever removed"
    "database-url"          = "Connection of benems_runtime"
    "database-url-migrator" = "Connection of benems_migrator"
    "database-url-drill"    = "Connection of benems_runtime to a restored copy of the database"
  }, var.live_signals == null ? {} : { "live-signals-url" = "Address of the broker of live signals, as valkeys://user:password@host:port" })

  runtime_secrets = {
    BENEMS_SECRET_KEY     = "secret-key"
    MFA_ENCRYPTION_KEY    = "mfa-encryption-key"
    OUTBOX_ENCRYPTION_KEY = "outbox-encryption-key"
    SOURCE_KEY_DIGEST_KEY = "source-key-digest-key"
    CHAT_FRANKING_KEYS    = "chat-franking-keys"
    DATABASE_URL          = "database-url"
  }
  # Whoever ends someone's access has to say so to the task that keeps sockets open.
  live_secrets = var.live_signals == null ? {} : { LIVE_SIGNALS_URL = "live-signals-url" }
  # Whoever has these can enter and end any call. The tasks left out end nobody's access: a migration, a rehearsal on a
  # copy, the reopening of accounts, and the sockets.
  roles_without_calls = ["migrator", "drill", "release", "socket"]
  media_secrets       = var.media == null ? {} : { MEDIA_API_KEY = "media-api-key", MEDIA_API_SECRET = "media-api-secret" }
  media_secret_names = merge(
    var.media == null ? {} : {
      "media-api-key"    = "Name of the key that signs requests to the media servers and their notices"
      "media-api-secret" = "That key, at least 32 characters; whoever has it can enter any call"
    },
    local.media_ha ? { "media-state-store-password" = "Password of the user benems-media in the state store of the media servers" } : {},
  )

  task_secrets = {
    for role in local.task_roles : role => merge(
      local.runtime_secrets,
      contains(["migrator", "drill"], role) ? {} : local.live_secrets,
      contains(local.roles_without_calls, role) ? {} : local.media_secrets,
      { DATABASE_URL = lookup({ migrator = "database-url-migrator", drill = "database-url-drill" }, role, "database-url") },
    )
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
