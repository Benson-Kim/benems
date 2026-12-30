variable "region" {
  description = "Region for everything here. An opt-in region must be enabled in this account first."
  type        = string
  default     = "af-south-1"
}

variable "availability_zones" {
  description = "Two zones of the region."
  type        = list(string)
  default     = ["af-south-1a", "af-south-1b"]

  validation {
    condition     = length(var.availability_zones) == 2 && length(distinct(var.availability_zones)) == 2
    error_message = "Name exactly two different zones."
  }
}

variable "account_id" {
  description = "The account that runs the application."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "An account id has 12 digits."
  }
}

variable "environment" {
  description = "Environment name; the same value as in the audit configuration."
  type        = string
  default     = "production"
}

variable "audit" {
  description = "The audit account and the for_application output of its configuration."
  type = object({
    account_id           = string
    audit_bucket         = string
    audit_retention_days = number
    control_bucket       = string
    signing_key_arn      = string
    audit_key_arn        = string
    control_key_arn      = string
    vault_arn            = string
  })

  validation {
    condition     = can(regex("^[0-9]{12}$", var.audit.account_id)) && var.audit.account_id != var.account_id
    error_message = "Give the 12-digit id of an account other than the application's."
  }

  validation {
    condition = alltrue([
      for arn in [var.audit.signing_key_arn, var.audit.audit_key_arn, var.audit.control_key_arn] :
      can(regex("^arn:aws:kms:${var.region}:${var.audit.account_id}:key/[0-9a-f-]{36}$", arn))
    ])
    error_message = "Each key must be a full key ARN in this region and the audit account."
  }

  validation {
    condition     = length(distinct([var.audit.signing_key_arn, var.audit.audit_key_arn, var.audit.control_key_arn])) == 3
    error_message = "Signing, audit batches and restore controls each have a key of their own."
  }

  validation {
    condition     = can(regex("^arn:aws:backup:${var.region}:${var.audit.account_id}:backup-vault:[A-Za-z0-9_-]{2,50}$", var.audit.vault_arn))
    error_message = "The vault must be a full vault ARN in this region and the audit account."
  }

  validation {
    condition = alltrue([
      for name in [var.audit.audit_bucket, var.audit.control_bucket] : can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", name))
    ])
    error_message = "Give bucket names, not ARNs or wildcards."
  }

  validation {
    condition     = var.audit.audit_retention_days >= 2562
    error_message = "Audit batches are locked for at least seven years, 2562 days."
  }
}

variable "vpc_cidr" {
  description = "Address range of the network, a /16."
  type        = string
  default     = "10.20.0.0/16"
}

variable "endpoint_zone_count" {
  description = "Zones with private service endpoints. 1 is cheaper; 2 keeps tasks starting when that one zone is down."
  type        = number
  default     = 1

  validation {
    condition     = contains([1, 2], var.endpoint_zone_count)
    error_message = "Use 1 or 2."
  }
}

variable "host_names" {
  description = "Public host names of the application, the one people use first. Links in invitations and notices use the first, and a passkey works only on the name it was made on. Every other name gets a 404 from the load balancer."
  type        = list(string)

  validation {
    condition     = length(var.host_names) > 0 && length(var.host_names) <= 5
    error_message = "Give between one and five host names."
  }
}

variable "certificate_arn" {
  description = "Certificate for the host names, in this region."
  type        = string
}

variable "mail_from" {
  description = "Sender address of the application's email."
  type        = string
}

variable "mail_domain" {
  description = "Domain verified for sending email."
  type        = string
}

variable "image_tag" {
  description = "Tag of the application image used when a task definition is first created. Deployments set later ones."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$", var.image_tag)) && lower(var.image_tag) != "latest"
    error_message = "Name one exact image. The tag latest can mean a different image tomorrow."
  }
}

variable "github_repository" {
  description = "The repository allowed to deploy, as owner@id/name@id. The ids stop a new repository that takes over an old name."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+@[0-9]+/[A-Za-z0-9_.-]+@[0-9]+$", var.github_repository))
    error_message = "Use owner@id/name@id, without wildcards. infra/README.md says where to find the ids."
  }
}

variable "github_environment" {
  description = "Deployment environment in that repository for updating the services. Protect it with required reviewers."
  type        = string
  default     = "production"

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+$", var.github_environment))
    error_message = "Use a plain name, without wildcards."
  }
}

variable "github_privileged_environment" {
  description = "Deployment environment for the maintenance, migration and drill tasks. Give it fewer and stricter reviewers."
  type        = string
  default     = "production-privileged"

  validation {
    condition = (
      can(regex("^[A-Za-z0-9_.-]+$", var.github_privileged_environment)) &&
      var.github_privileged_environment != var.github_environment
    )
    error_message = "Use a plain name, without wildcards, that differs from github_environment."
  }
}

variable "alert_emails" {
  description = "Addresses that receive alarms. Each must confirm the subscription."
  type        = list(string)
}

variable "database_instance_class" {
  description = "Size of the database server."
  type        = string
  default     = "db.t4g.small"
}

variable "database_multi_az" {
  description = "Keep a standby in the second zone. Doubles the database cost."
  type        = bool
  default     = true
}

variable "database_storage_gb" {
  description = "Storage to start with; it grows by itself up to five times this."
  type        = number
  default     = 20
}

variable "backup_retention_days" {
  description = "Days of automated backups, during which any moment can be restored."
  type        = number
  default     = 35
}

variable "web" {
  description = "Size and number of web tasks."
  type = object({
    cpu    = optional(number, 512)
    memory = optional(number, 1024)
    count  = optional(number, 2)
  })
  default = {}
}

variable "cpu_architecture" {
  description = "Processor the image is built for. ARM64 costs about a fifth less."
  type        = string
  default     = "ARM64"

  validation {
    condition     = contains(["ARM64", "X86_64"], var.cpu_architecture)
    error_message = "Use ARM64 or X86_64."
  }
}

variable "documents_worker" {
  description = "Checks uploads and writes exports. It rebuilds files in memory, so give it at least 2048. Zero copies until the image has its command."
  type = object({
    cpu    = optional(number, 512)
    memory = optional(number, 2048)
    count  = optional(number, 0)
  })
  default = {}

  validation {
    condition     = var.documents_worker.memory >= 2048
    error_message = "Rebuilding a file needs at least 2048 MB."
  }
}

variable "malware_scanner" {
  description = "Scanner inside this network that the documents worker asks about each upload. Null refuses every upload."
  type = object({
    host              = string
    port              = optional(number, 3310)
    security_group_id = string
  })
  default = null
}

variable "live_signals" {
  description = "Message broker inside this network that tells open connections what changed. Null opens no sockets, and browsers ask the API every few seconds instead."
  type = object({
    port              = optional(number, 6379)
    security_group_id = string
  })
  default = null
}

variable "socket" {
  description = "Size of the one task that keeps sockets open. It exists only with live_signals."
  type = object({
    cpu    = optional(number, 256)
    memory = optional(number, 512)
  })
  default = {}
}

variable "media" {
  description = "Media servers for calls. Null runs none, and nobody can start a call. The certificate covers rtc. and turn. before the first of host_names. infra/README.md says what the machine image must hold."
  type = object({
    image_id                  = string
    certificate_arn           = string
    state_store_user_group_id = optional(string)
  })
  default = null

  validation {
    condition     = var.media == null ? true : can(regex("^ami-[0-9a-f]{8,17}$", var.media.image_id))
    error_message = "Name one exact machine image, as ami- and its id."
  }
}

variable "media_ha_enabled" {
  description = "Run a media server in each of the two zones, with a shared state store, instead of one small server. A call still ends when its own server stops."
  type        = bool
  default     = false

  validation {
    condition     = !var.media_ha_enabled || try(var.media.state_store_user_group_id, null) != null
    error_message = "Two media servers share a state store: give media.state_store_user_group_id, the user group that may sign in to it."
  }
}

variable "calls_turn_audio_only" {
  description = "Switch cameras and shared screens off in every call, to stop the cost of traffic from rising."
  type        = bool
  default     = false
}

variable "media_egress_price_per_gb" {
  description = "Price in US dollars of a GB sent from the region to the internet. The alarm for a day's cost is worked out from it."
  type        = number
  default     = 0.154

  validation {
    condition     = var.media_egress_price_per_gb > 0
    error_message = "Give a price above zero."
  }
}

variable "enable_governance_recording" {
  description = "Create the bucket, the key and the role for recordings of board meetings. They are kept once made, so this cannot simply be switched off again."
  type        = bool
  default     = false
}

variable "schedules" {
  description = "When each maintenance command runs."
  type        = map(string)
  default = {
    kh_handle_trap_hits           = "rate(5 minutes)"
    kh_ship_restore_controls      = "rate(5 minutes)"
    kh_send_notices               = "rate(5 minutes)"
    kh_expire_grants              = "rate(15 minutes)"
    kh_mission_jobs               = "rate(15 minutes)"
    kh_tend_chat                  = "rate(15 minutes)"
    kh_ship_audit_worm            = "rate(1 hour)"
    kh_run_erasures               = "rate(1 hour)"
    kh_purge_expired              = "cron(30 1 * * ? *)"
    kh_queue_majority_transitions = "cron(0 2 * * ? *)"
  }
}

variable "maintenance" {
  description = "Stop the web and worker services and the schedules, for a restore."
  type        = bool
  default     = false
}

variable "account_release_task" {
  description = "Allow a task that two custodians can type into, to reopen the first accounts after a restore. Switch it on only for that and off again afterwards."
  type        = bool
  default     = false
}

variable "requests_per_address" {
  description = "Requests one address may send in five minutes before it is blocked. A school or office shares one address."
  type        = number
  default     = 6000
}

variable "sign_in_requests_per_address" {
  description = "The same for sign-in and invitation paths."
  type        = number
  default     = 300
}
