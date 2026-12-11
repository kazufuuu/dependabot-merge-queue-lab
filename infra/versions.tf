terraform {
  required_version = "= 1.17.3"

  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "~> 3.8.0"
    }
    null = {
      source  = "hashicorp/null"
      version = "~> 3.3.0"
    }
  }
}
