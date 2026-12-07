output "account_id" {
  value = data.aws_caller_identity.current.account_id
}

output "region" {
  value = var.region
}

output "bucket_name" {
  value = aws_s3_bucket.landing.bucket
}

output "bucket_arn" {
  value = aws_s3_bucket.landing.arn
}
