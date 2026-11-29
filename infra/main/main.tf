terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  backend "s3" {
    bucket       = "codejam-tfstate-888689904745"
    key          = "codejam/terraform.tfstate" # object path inside bucket
    region       = "us-east-2"
    use_lockfile = true # writes codejam/terraform.tfstate.tflock while a plan or apply runs
    encrypt      = true
  }
}

provider "aws" {
  region = "us-east-2"
  default_tags {
    tags = { project = "codejam", managedBy = "terraform" }
  }
}
