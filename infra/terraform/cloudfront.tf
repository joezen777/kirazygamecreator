# HTTPS front door on the free *.cloudfront.net domain (1 TB/mo free). Origin is the instance's oauth2-proxy.
resource "aws_cloudfront_distribution" "this" {
  enabled         = true
  comment         = "${var.name} kiro crew"
  price_class     = "PriceClass_100"
  http_version    = "http2"
  is_ipv6_enabled = false

  origin {
    origin_id   = "gw"
    domain_name = aws_eip.gw.public_dns
    # Origin-verify secret: the SG admits every CloudFront distribution (any AWS customer's), so nginx on the
    # instance also requires this header. CloudFront->EC2 is still plain HTTP (see docs/auth-proxy.md, residual risks).
    custom_header {
      name  = "X-Origin-Verify"
      value = random_password.origin.result
    }
    custom_origin_config {
      http_port                = 80
      https_port               = 443
      origin_protocol_policy   = "http-only"
      origin_ssl_protocols     = ["TLSv1.2"]
      origin_read_timeout      = 60
      origin_keepalive_timeout = 60
    }
  }

  default_cache_behavior {
    target_origin_id         = "gw"
    viewer_protocol_policy   = "redirect-to-https"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad" # Managed-CachingDisabled
    origin_request_policy_id = "216adef6-5c7f-47e4-b989-5492eafa07d3" # Managed-AllViewer (cookies, headers, WebSocket)
  }
  restrictions {
    geo_restriction { restriction_type = "none" }
  }
  viewer_certificate { cloudfront_default_certificate = true }
}
