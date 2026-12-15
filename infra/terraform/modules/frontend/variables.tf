variable "name_prefix" {
  description = "Prefix for resource names, e.g. mpr-dev."
  type        = string
}

variable "price_class" {
  description = "CloudFront price class (PriceClass_100 = North America and Europe edges only)."
  type        = string
  default     = "PriceClass_100"
}

variable "api_origin_domain" {
  description = "Domain of the API Gateway HTTP API origin. Empty while the app is down."
  type        = string
  default     = ""
}
