terraform {
  # OCI Resource Manager runs Terraform 1.5.x, so use no language feature newer
  # than 1.5. Keep a single constraint: Resource Manager's zip-upload version
  # parser fails on a comma-separated form ("Invalid Terraform version: .").
  required_version = ">= 1.5.0"

  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 6.30"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
  }
}
