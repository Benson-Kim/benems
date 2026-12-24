output "name" {
  description = "Bucket name. Whoever uses it waits for the policy that lets them write."
  value       = var.name
  depends_on  = [aws_s3_bucket_policy.this]
}

output "arn" {
  description = "Bucket ARN."
  value       = "arn:aws:s3:::${var.name}"
}

output "lock" {
  description = "Default lock of new objects, or null."
  value       = var.object_lock
}

output "policy" {
  description = "The bucket policy, for checking its rules."
  value       = aws_s3_bucket_policy.this.policy
}
