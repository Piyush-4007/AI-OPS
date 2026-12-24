# A short-lived EKS cluster for a demo. No NAT gateway, load balancer or extra disks, and
# nothing is reachable from the internet except the Kubernetes API from one address.
terraform {
  required_version = ">= 1.10"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 6.0" }
    archive = { source = "hashicorp/archive", version = "~> 2.0" }
    time    = { source = "hashicorp/time", version = "~> 0.13" }
  }
}

variable "my_ip" {
  description = "The only public address that may reach the Kubernetes API"
  type        = string
}

variable "hours" {
  description = "The cluster deletes itself after this many hours"
  type        = number
  default     = 3
}

locals { name = "aiops-demo" }

provider "aws" {
  region = "us-east-1"
  default_tags { tags = { Project = local.name } }
}

data "aws_availability_zones" "zones" {
  state = "available"
  filter {
    name   = "zone-id"
    values = ["use1-az1", "use1-az2", "use1-az4", "use1-az6"] # EKS does not support use1-az3.
  }
}

# --- network

resource "aws_vpc" "demo" {
  cidr_block           = "10.40.0.0/16"
  enable_dns_hostnames = true
  tags                 = { Name = local.name }
}

resource "aws_internet_gateway" "demo" { vpc_id = aws_vpc.demo.id }

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.demo.id
  cidr_block              = cidrsubnet(aws_vpc.demo.cidr_block, 8, count.index)
  availability_zone       = data.aws_availability_zones.zones.names[count.index]
  map_public_ip_on_launch = true # The node needs a way out, and a NAT gateway costs more than the node.
  tags                    = { Name = "${local.name}-${count.index}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.demo.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.demo.id
  }
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# --- cluster

data "aws_iam_policy_document" "assume" {
  for_each = toset(["eks", "ec2", "lambda"])
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["${each.key}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "cluster" {
  name               = "${local.name}-cluster"
  assume_role_policy = data.aws_iam_policy_document.assume["eks"].json
}

resource "aws_iam_role_policy_attachment" "cluster" {
  role       = aws_iam_role.cluster.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
}

resource "aws_eks_cluster" "demo" {
  name     = local.name
  role_arn = aws_iam_role.cluster.arn
  version  = "1.36"

  bootstrap_self_managed_addons = false
  access_config {
    authentication_mode                         = "API"
    bootstrap_cluster_creator_admin_permissions = true
  }
  vpc_config {
    subnet_ids              = aws_subnet.public[*].id
    endpoint_private_access = true
    endpoint_public_access  = true
    public_access_cidrs     = ["${var.my_ip}/32"]
  }
  upgrade_policy { support_type = "STANDARD" } # Never moves to extended support, which costs six times more.
  depends_on = [aws_iam_role_policy_attachment.cluster, aws_route_table_association.public]
}

resource "aws_iam_role" "node" {
  name               = "${local.name}-node"
  assume_role_policy = data.aws_iam_policy_document.assume["ec2"].json
}

resource "aws_iam_role_policy_attachment" "node" {
  for_each   = toset(["AmazonEKSWorkerNodePolicy", "AmazonEKS_CNI_Policy", "AmazonEC2ContainerRegistryPullOnly"])
  role       = aws_iam_role.node.name
  policy_arn = "arn:aws:iam::aws:policy/${each.key}"
}

resource "aws_launch_template" "node" {
  name_prefix = local.name
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # Pods cannot reach the node's AWS credentials.
  }
  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_size           = 20
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }
  tag_specifications {
    resource_type = "instance"
    tags          = { Name = local.name, Project = local.name }
  }
  tag_specifications {
    resource_type = "volume"
    tags          = { Name = local.name, Project = local.name }
  }
}

resource "aws_eks_addon" "network" {
  for_each = {
    vpc-cni    = jsonencode({ enableNetworkPolicy = "true" })
    kube-proxy = null
  }
  cluster_name         = aws_eks_cluster.demo.name
  addon_name           = each.key
  configuration_values = each.value
}

resource "aws_eks_node_group" "demo" {
  cluster_name    = aws_eks_cluster.demo.name
  node_group_name = local.name
  node_role_arn   = aws_iam_role.node.arn
  subnet_ids      = aws_subnet.public[*].id
  instance_types  = ["t3.large"]
  scaling_config {
    desired_size = 1
    min_size     = 1
    max_size     = 1
  }
  launch_template {
    id      = aws_launch_template.node.id
    version = aws_launch_template.node.latest_version
  }
  depends_on = [aws_iam_role_policy_attachment.node, aws_eks_addon.network]
}

resource "aws_eks_addon" "coredns" {
  cluster_name         = aws_eks_cluster.demo.name
  addon_name           = "coredns"
  configuration_values = jsonencode({ replicaCount = 1 })
  depends_on           = [aws_eks_node_group.demo]
}

# --- safety net: deletes the node and the cluster after the deadline, even if the laptop is off

resource "time_offset" "deadline" { offset_hours = var.hours }

data "archive_file" "cleanup" {
  type        = "zip"
  source_file = "${path.module}/cleanup.py"
  output_path = "${path.module}/cleanup.zip"
}

resource "aws_iam_role" "cleanup" {
  name               = "${local.name}-cleanup"
  assume_role_policy = data.aws_iam_policy_document.assume["lambda"].json
}

data "aws_caller_identity" "me" {}

resource "aws_iam_role_policy" "cleanup" {
  role = aws_iam_role.cleanup.id
  policy = jsonencode({ Version = "2012-10-17", Statement = [{
    Effect = "Allow"
    Action = ["eks:DeleteNodegroup", "eks:DescribeNodegroup", "eks:DeleteCluster", "eks:DescribeCluster"]
    Resource = [
      "arn:aws:eks:us-east-1:${data.aws_caller_identity.me.account_id}:cluster/${local.name}",
      "arn:aws:eks:us-east-1:${data.aws_caller_identity.me.account_id}:nodegroup/${local.name}/${local.name}/*",
    ]
  }] })
}

resource "aws_lambda_function" "cleanup" {
  function_name    = "${local.name}-cleanup"
  role             = aws_iam_role.cleanup.arn
  runtime          = "python3.13"
  handler          = "cleanup.handler"
  filename         = data.archive_file.cleanup.output_path
  source_code_hash = data.archive_file.cleanup.output_base64sha256
  timeout          = 30
  environment { variables = { DEADLINE = time_offset.deadline.rfc3339, NAME = local.name } }
}

resource "aws_cloudwatch_event_rule" "cleanup" {
  name                = "${local.name}-cleanup"
  schedule_expression = "rate(5 minutes)"
}

resource "aws_cloudwatch_event_target" "cleanup" {
  rule = aws_cloudwatch_event_rule.cleanup.name
  arn  = aws_lambda_function.cleanup.arn
}

resource "aws_lambda_permission" "cleanup" {
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.cleanup.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.cleanup.arn
}

output "deletes_itself_at" { value = time_offset.deadline.rfc3339 }
