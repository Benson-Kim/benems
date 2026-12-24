variable "region" {
  description = "Region of the state bucket."
  type        = string
  default     = "af-south-1"
}

variable "account_id" {
  description = "Account this runs in."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "An account id has 12 digits."
  }
}

variable "environment" {
  description = "Environment name, such as production."
  type        = string
}

variable "account_purpose" {
  description = "application or audit."
  type        = string

  validation {
    condition     = contains(["application", "audit"], var.account_purpose)
    error_message = "Use application or audit."
  }
}
