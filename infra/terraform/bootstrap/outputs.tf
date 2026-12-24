output "backend" {
  description = "Save as backend.hcl in the configuration for this account, adding its key."
  value = {
    bucket     = module.state.name
    region     = var.region
    kms_key_id = aws_kms_key.state.arn
  }
}
