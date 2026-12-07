output "storage_integration" {
  value = snowflake_storage_integration_aws.s3.name
}

output "iam_role_arn" {
  value = aws_iam_role.snowflake.arn
}

output "allowed_location" {
  value = local.allowed_s3url
}
