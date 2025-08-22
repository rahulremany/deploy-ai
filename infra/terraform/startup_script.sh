#!/bin/bash
# Startup script for GCP GPU instances

# Install Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sh get-docker.sh
systemctl start docker
systemctl enable docker

# Install Docker Compose
curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose

# Install NVIDIA Container Toolkit for GPU support
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/nvidia-docker/gpgkey | apt-key add -
curl -s -L https://nvidia.github.io/nvidia-docker/$distribution/nvidia-docker.list | tee /etc/apt/sources.list.d/nvidia-docker.list

apt-get update && apt-get install -y nvidia-docker2
systemctl restart docker

# Create application directory
mkdir -p /opt/deploy-ai
cd /opt/deploy-ai

# Write docker-compose configuration
cat > docker-compose.yaml << 'EOF'
${docker_compose_content}
EOF

# Setup environment
echo "DEPLOYMENT_PLATFORM=gcp" >> .env
echo "GPU_ENABLED=true" >> .env

# Pull and start services
docker-compose pull
docker-compose up -d

# Install monitoring agent
curl -sSO https://dl.google.com/cloudagents/add-monitoring-agent-repo.sh
bash add-monitoring-agent-repo.sh
apt-get update
apt-get install -y stackdriver-agent
