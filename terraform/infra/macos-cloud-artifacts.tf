resource "aws_s3_bucket" "macos_cloud_artifacts" {
  bucket = "keykey-macos-cloud-artifacts-${data.aws_caller_identity.current.account_id}"

  tags = {
    Component = "macos-xcode-cloud"
  }
}

resource "aws_s3_bucket_public_access_block" "macos_cloud_artifacts" {
  bucket = aws_s3_bucket.macos_cloud_artifacts.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "macos_cloud_artifacts" {
  bucket = aws_s3_bucket.macos_cloud_artifacts.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "macos_cloud_artifacts" {
  bucket = aws_s3_bucket.macos_cloud_artifacts.id

  rule {
    id     = "expire-test-packages"
    status = "Enabled"

    filter {}

    expiration {
      days = 7
    }
  }
}
