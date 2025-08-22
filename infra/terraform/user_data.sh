#!/bin/bash
# User data script for AWS GPU instance initialization

# Update system packages
yum update -y

# Install Docker
amazon-linux-extras install docker -y
systemctl start docker
systemctl enable docker
usermod -a -G docker ec2-user

# Install Docker Compose
curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose

# Install NVIDIA Docker runtime for GPU support
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/nvidia-docker/gpgkey | apt-key add -
curl -s -L https://nvidia.github.io/nvidia-docker/$distribution/nvidia-docker.list | tee /etc/apt/sources.list.d/nvidia-docker.list

# Create application directory
mkdir -p /opt/deploy-ai
cd /opt/deploy-ai

# Write docker-compose configuration
cat > docker-compose.yaml << 'EOF'
${docker_compose_content}
EOF

# Pull and start the application
docker-compose pull
docker-compose up -d

# Setup log rotation
cat > /etc/logrotate.d/deploy-ai << 'EOF'
/opt/deploy-ai/logs/*.log {
    daily
    missingok
    rotate 7
    compress
    delaycompress
    notifempty
    postrotate
        docker-compose restart
    endscript
}
EOF
