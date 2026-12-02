# EC2 efímera: cambia `var.git_sha` → cambia user_data → instancia nueva (create_before_destroy).

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_ssm_parameter" "ubuntu_ami" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_security_group" "api" {
  name        = "${local.name}-api"
  description = "HTTP/HTTPS publico hacia Caddy (servicio web)"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description = "HTTP (desafio ACME y redireccion)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# ---------- IAM de la instancia (sin claves: S3, SSM) ----------
resource "aws_iam_role" "api" {
  name = "${local.name}-ec2"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "ec2.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "api" {
  role = aws_iam_role.api.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "DocsRead", Effect = "Allow", Action = ["s3:GetObject"], Resource = "${data.aws_s3_bucket.docs.arn}/*" },
      { Sid = "DocsList", Effect = "Allow", Action = ["s3:ListBucket"], Resource = data.aws_s3_bucket.docs.arn },
      {
        Sid      = "Interactions", Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"],
        Resource = "${data.aws_s3_bucket.docs.arn}/interactions/*"
      },
      {
        Sid      = "Secrets", Effect = "Allow", Action = ["ssm:GetParameter", "ssm:GetParameters"],
        Resource = "arn:aws:ssm:${var.region}:${local.account_id}:parameter${var.ssm_prefix}/*"
      },
    ]
  })
}

# Acceso por Session Manager (sin SSH ni llaves).
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.api.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "api" {
  name = "${local.name}-ec2"
  role = aws_iam_role.api.name
}

# ---------- Endpoint estable ----------
resource "aws_eip" "api" {
  domain = "vpc"
}

resource "aws_instance" "api" {
  ami                         = data.aws_ssm_parameter.ubuntu_ami.value
  instance_type               = var.instance_type
  subnet_id                   = data.aws_subnets.default.ids[0]
  vpc_security_group_ids      = [aws_security_group.api.id]
  iam_instance_profile        = aws_iam_instance_profile.api.name
  user_data_replace_on_change = true

  # La EC2 clona el repo en `git_sha` y levanta el MISMO docker-compose.yml que en local (construye las imágenes).
  user_data = templatefile("${path.module}/user_data.sh.tftpl", {
    region            = var.region
    git_sha           = var.git_sha
    repo_url          = var.repo_url
    supabase_anon_key = var.supabase_anon_key
    ssm_prefix        = var.ssm_prefix
    app_domain        = local.app_domain
    docs_bucket       = data.aws_s3_bucket.docs.bucket
    openai_model      = var.openai_model
    langsmith_project = var.langsmith_project
  })

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 2 # contenedores Docker acceden a IMDS (credenciales del rol)
  }

  root_block_device {
    volume_size = 20
    volume_type = "gp3"
  }

  lifecycle {
    create_before_destroy = true
  }

  tags = { Name = "${local.name}-api" }
}

resource "aws_eip_association" "api" {
  allocation_id = aws_eip.api.id
  instance_id   = aws_instance.api.id
}
