data "aws_vpc" "default" { default = true }
data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}
data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

# Only CloudFront can reach the instance (port 80). No SSH; use SSM Session Manager.
resource "aws_security_group" "gw" {
  name_prefix = "${var.name}-gw-"
  vpc_id      = data.aws_vpc.default.id
  ingress {
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    prefix_list_ids = [data.aws_ec2_managed_prefix_list.cloudfront.id]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
  lifecycle { create_before_destroy = true }
}

# Elastic IP (free while attached) gives CloudFront a stable origin without a cycle with user_data.
resource "aws_eip" "gw" { domain = "vpc" }
resource "aws_eip_association" "gw" {
  instance_id   = aws_instance.gw.id
  allocation_id = aws_eip.gw.id
}
