variable "name" {
  description = "Full bucket name."
  type        = string
}

variable "kms_key_arn" {
  description = "Key that encrypts new objects. Null uses the storage service's own keys, for log buckets that accept nothing else."
  type        = string
  default     = null
}

variable "expire_after_days" {
  description = "Delete objects this many days after they are written. Null keeps them."
  type        = number
  default     = null
}

variable "previous_versions_days" {
  description = "Days a deleted or replaced version can still be recovered."
  type        = number
  default     = 30
}

variable "object_lock" {
  description = "Default lock for new objects. Can only be chosen when the bucket is created."
  type = object({
    mode = string
    days = number
  })
  default = null

  validation {
    condition     = var.object_lock == null ? true : contains(["GOVERNANCE", "COMPLIANCE"], var.object_lock.mode)
    error_message = "The lock mode must be GOVERNANCE or COMPLIANCE."
  }
}

variable "statements" {
  description = "Bucket policy statements added to the one that refuses unencrypted connections."
  type        = any
  default     = []
}

variable "access_log_bucket" {
  description = "Bucket that receives access logs. Null for the log bucket itself."
  type        = string
  default     = null
}
