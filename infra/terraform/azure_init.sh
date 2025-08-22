#!/bin/bash
# Azure VM initialization script for Deploy.ai

# Update system
apt-get update -y

# Install Docker
curl -fsSL https://get.docker.com -o get-docker.sh
sh get-docker.sh
systemctl start docker
systemctl enable docker
usermod -aG docker adminuser

# Install Docker Compose
curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
chmod +x /usr/local/bin/docker-compose

# Install NVIDIA drivers and Docker runtime
apt-get install -y ubuntu-drivers-common
ubuntu-drivers autoinstall

# Install NVIDIA Container Toolkit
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

# Setup environment for Azure
echo "DEPLOYMENT_PLATFORM=azure" >> .env
echo "GPU_ENABLED=true" >> .env

# Install Azure CLI
curl -sL https://aka.ms/InstallAzureCLIDeb | bash

# Pull and start services
docker-compose pull
docker-compose up -d

# Setup Azure monitoring
wget https://github.com/Azure/azure-linux-extensions/raw/master/AzureMonitorAgent/manifest.xml
# Azure monitoring agent setup would go here in production
