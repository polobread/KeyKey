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

# Only the protected Cloud release workflow receives this identity's access key.
# Create/rotate its access key outside Terraform so private credentials never enter state.
resource "aws_iam_user" "macos_cloud_upload" {
  name = "keykey-macos-cloud-upload"
}

resource "aws_iam_user_policy" "macos_cloud_upload" {
  name = "put-macos-cloud-handoff"
  user = aws_iam_user.macos_cloud_upload.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:PutObject"]
      Resource = ["${aws_s3_bucket.macos_cloud_artifacts.arn}/macos/*"]
      Condition = {
        StringEquals = {
          "s3:x-amz-server-side-encryption" = "AES256"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "macos_cloud_receive" {
  name = "read-macos-cloud-handoff"
  role = data.aws_iam_role.github_release_service.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:GetObject"]
      Resource = ["${aws_s3_bucket.macos_cloud_artifacts.arn}/macos/*"]
    }]
  })
}
