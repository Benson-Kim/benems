variable "region" {
  description = "Region for everything here. An opt-in region must be enabled in this account first."
  type        = string
  default     = "af-south-1"
}

variable "account_id" {
  description = "The isolated audit and backup account."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id)) && var.account_id != var.application_account_id
    error_message = "Give the 12-digit id of an account other than the application's."
  }
}

variable "application_account_id" {
  description = "The account that runs the application."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.application_account_id))
    error_message = "An account id has 12 digits."
  }
}

variable "environment" {
  description = "Environment name; the same value as in the application configuration."
  type        = string
  default     = "production"
}

variable "audit_retention_days" {
  description = "Days an audit batch stays locked. In Compliance mode nobody can shorten this or delete a batch earlier, not even the account owner. After raising it, pass the new output on to the application configuration: until then the bucket refuses new batches."
  type        = number
  default     = 2562

  validation {
    condition     = var.audit_retention_days >= 2562
    error_message = "Audit batches are locked for at least seven years, 2562 days."
  }
}

variable "restore_control_lock_days" {
  description = "Days a restore control cannot be deleted without a special permission. Longer than any backup is kept."
  type        = number
  default     = 400

  validation {
    condition     = var.restore_control_lock_days >= var.backup_retention_days
    error_message = "Restore controls must outlive every backup, or a restore could undo a revocation."
  }
}

variable "backup_retention_days" {
  description = "Days each daily copy of the database is kept in this account."
  type        = number
  default     = 35

  validation {
    condition     = var.backup_retention_days >= 35
    error_message = "Keep each copy for at least 35 days. The vault lock makes this final after three days."
  }
}

variable "return_copies_to_application" {
  description = "Lets the application account read database copies that are sent back to it. Only on while restoring one."
  type        = bool
  default     = false
}
