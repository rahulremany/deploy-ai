# Deploy.ai - AI Model Control Platform (MCP)

A production-ready AI deployment automation platform for managing large language models (LLMs) across multiple cloud providers with GPU acceleration.

## 🚀 Features

- **Multi-Cloud Deployment** - Deploy on AWS, GCP, and Azure with Terraform automation
- **GPU-Accelerated Inference** - Optimized for NVIDIA GPUs with sub-200ms latency
- **Auto-Scaling** - Kubernetes-based horizontal scaling with intelligent load balancing
- **Real-Time APIs** - REST and WebSocket endpoints for sync/async inference
- **Background Processing** - Celery task queue for large batch operations
- **Caching Layer** - Redis-powered response caching for improved performance
- **Live Monitoring** - WebSocket dashboard with GPU utilization and metrics
- **Production Ready** - Docker containers, NGINX load balancing, CI/CD pipeline

## 🏗️ Architecture

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Load Balancer │────│   FastAPI App   │────│  Celery Workers │
│     (NGINX)     │    │   (REST/WS)     │    │  (GPU Inference)│
└─────────────────┘    └─────────────────┘    └─────────────────┘
         │                       │                       │
         │                       └───────┬───────────────┘
         │                               │
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Monitoring    │    │      Redis      │    │   Kubernetes    │
│   Dashboard     │    │   (Cache/Queue) │    │   (Orchestration)│
└─────────────────┘    └─────────────────┘    └─────────────────┘
```

## 🛠️ Tech Stack

- **Backend**: FastAPI, Python 3.9+
- **Infrastructure**: Docker, Kubernetes, Terraform
- **Queue**: Celery + Redis
- **APIs**: REST + WebSocket
- **Cloud**: AWS, GCP, Azure
- **Monitoring**: Custom dashboard with Chart.js
- **CI/CD**: GitHub Actions
- **GPU**: CUDA, PyTorch, Transformers

## 📋 Prerequisites

- Docker and Docker Compose
- Python 3.9+
- Redis (for local development)
- NVIDIA drivers (for GPU support)
- Cloud provider CLI tools (for deployment)

## 🚀 Quick Start

### Local Development

1. **Clone the repository**
   ```bash
   git clone https://github.com/your-org/deploy-ai-build.git
   cd deploy-ai-build
   ```

2. **Set up environment**
   ```bash
   cp docker/env.example .env
   # Edit .env with your configuration
   ```

3. **Start with Docker Compose**
   ```bash
   docker-compose up -d
   ```

4. **Verify services**
   ```bash
   # API health check
   curl http://localhost:8000/health
   
   # Monitoring dashboard
   open http://localhost:8080
   
   # API documentation
   open http://localhost:8000/docs
   ```

### API Usage Examples

#### REST API Inference
```bash
curl -X POST "http://localhost:8000/api/v1/inference" \
  -H "Authorization: Bearer sk-deploy-ai-dev" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-4",
    "messages": [
      {"role": "user", "content": "Explain quantum computing"}
    ],
    "max_tokens": 100
  }'
```

#### WebSocket Streaming
```javascript
const ws = new WebSocket('ws://localhost:8000/ws/inference?api_key=sk-deploy-ai-dev');

ws.onopen = () => {
  ws.send(JSON.stringify({
    type: 'inference_request',
    request: {
      model: 'gpt-4',
      messages: [
        {role: 'user', content: 'Write a haiku about AI'}
      ],
      max_tokens: 50
    }
  }));
};

ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  if (data.type === 'token') {
    process.stdout.write(data.content);
  }
};
```

#### Async Inference
```bash
# Submit async task
TASK_ID=$(curl -X POST "http://localhost:8000/api/v1/inference/async" \
  -H "Authorization: Bearer sk-deploy-ai-dev" \
  -H "Content-Type: application/json" \
  -d '{"model": "gpt-4", "messages": [{"role": "user", "content": "Hello"}]}' \
  | jq -r '.task_id')

# Check status
curl "http://localhost:8000/api/v1/inference/status/$TASK_ID" \
  -H "Authorization: Bearer sk-deploy-ai-dev"
```

## ☁️ Cloud Deployment

### AWS Deployment

1. **Configure credentials**
   ```bash
   export AWS_ACCESS_KEY_ID=your-key
   export AWS_SECRET_ACCESS_KEY=your-secret
   export AWS_DEFAULT_REGION=us-west-2
   ```

2. **Deploy infrastructure**
   ```bash
   cd infra/terraform
   terraform init
   terraform plan -var="environment=production"
   terraform apply
   ```

3. **Deploy to Kubernetes**
   ```bash
   aws eks update-kubeconfig --name deploy-ai-production
   kubectl apply -f ../k8s/
   ```

### GCP Deployment

1. **Configure credentials**
   ```bash
   gcloud auth login
   gcloud config set project your-project-id
   ```

2. **Deploy infrastructure**
   ```bash
   cd infra/terraform
   terraform init
   terraform plan -var="gcp_project_id=your-project"
   terraform apply -var="gcp_project_id=your-project"
   ```

3. **Deploy to GKE**
   ```bash
   gcloud container clusters get-credentials deploy-ai-gke-cluster --zone us-central1-a
   kubectl apply -f ../k8s/
   ```

### Azure Deployment

1. **Configure credentials**
   ```bash
   az login
   az account set --subscription "your-subscription-id"
   ```

2. **Deploy infrastructure**
   ```bash
   cd infra/terraform
   terraform init
   terraform plan -var="azure_location=East US"
   terraform apply
   ```

3. **Deploy to AKS**
   ```bash
   az aks get-credentials --resource-group rg-deploy-ai-prod --name aks-deploy-ai
   kubectl apply -f ../k8s/
   ```

## 🔧 Configuration

### Environment Variables

Key configuration options in `.env`:

```bash
# Core settings
ENVIRONMENT=production
GPU_ENABLED=true
LOG_LEVEL=info

# API Keys
OPENAI_API_KEY=sk-your-openai-key
ANTHROPIC_API_KEY=sk-ant-your-anthropic-key
DEPLOY_AI_API_KEYS=sk-deploy-ai-prod

# Cloud credentials
AWS_ACCESS_KEY_ID=your-aws-key
GCP_PROJECT_ID=your-gcp-project
AZURE_SUBSCRIPTION_ID=your-azure-sub

# Performance tuning
UVICORN_WORKERS=4
CELERY_WORKERS=2
CACHE_MODELS_ON_START=true
```

### GPU Configuration

For GPU-enabled inference:

```bash
# Enable GPU support
export GPU_ENABLED=true
export GPU_COUNT=1

# Start with GPU runtime
docker-compose --profile gpu up -d
```

### Auto-Scaling Configuration

Configure auto-scaling thresholds in Kubernetes:

```yaml
# In infra/k8s/service.yaml
spec:
  minReplicas: 2
  maxReplicas: 10
  metrics:
  - type: Resource
    resource:
      name: cpu
      target:
        type: Utilization
        averageUtilization: 70
```

## 📊 Monitoring

### Built-in Dashboard

Access the monitoring dashboard at `http://localhost:8080`:
- Real-time request metrics
- GPU utilization graphs
- System resource monitoring
- Deployment status tracking

### External Monitoring

The platform includes Prometheus and Grafana integration:

```bash
# Start monitoring stack
docker-compose --profile monitoring up -d

# Access Grafana
open http://localhost:3000
# Username: admin, Password: admin
```

### Key Metrics

- **Inference Latency**: Average response time per model
- **Throughput**: Requests per second
- **Error Rate**: Failed requests percentage
- **GPU Utilization**: Memory and compute usage
- **Cache Hit Rate**: Redis cache efficiency
- **Auto-scaling Events**: Scaling operations log

## 🧪 Testing

### Run Tests

```bash
# Unit tests
python -m pytest tests/ -v

# With coverage
pytest tests/ --cov=app --cov-report=html

# Load testing
docker run --rm -i grafana/k6 run - < tests/load_test.js
```

### API Testing

```bash
# Health check
curl -f http://localhost:8000/health

# Model listing
curl -H "Authorization: Bearer sk-deploy-ai-dev" \
  http://localhost:8000/api/v1/models

# Inference test
curl -X POST -H "Authorization: Bearer sk-deploy-ai-dev" \
  -H "Content-Type: application/json" \
  -d '{"model":"gpt-4","messages":[{"role":"user","content":"Hello"}]}' \
  http://localhost:8000/api/v1/inference
```

## 🔒 Security

### API Authentication

All endpoints require Bearer token authentication:

```bash
curl -H "Authorization: Bearer your-api-key" \
  http://localhost:8000/api/v1/inference
```

### Rate Limiting

Built-in rate limiting via NGINX:
- API endpoints: 10 requests/second
- Inference endpoints: 5 requests/second
- Burst allowance: 20 requests

### SSL/TLS

Enable HTTPS in production:

```bash
# Generate certificates
openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
  -keyout docker/ssl/deploy-ai.key \
  -out docker/ssl/deploy-ai.crt

# Enable SSL in .env
SSL_ENABLED=true
```

## 🚀 Performance Optimization

### GPU Memory Management

```python
# Configure GPU memory growth
export TF_FORCE_GPU_ALLOW_GROWTH=true
export CUDA_DEVICE_ORDER=PCI_BUS_ID
```

### Model Caching

Pre-load models for faster inference:

```bash
# Cache models on startup
CACHE_MODELS_ON_START=true docker-compose up
```

### Redis Optimization

Tune Redis for your workload:

```bash
# In docker/redis.conf
maxmemory 2gb
maxmemory-policy allkeys-lru
save 900 1
```

## 📈 Scaling

### Horizontal Scaling

Scale individual services:

```bash
# Scale API servers
kubectl scale deployment deploy-ai-inference --replicas=5

# Scale workers
docker-compose up --scale worker=4
```

### Vertical Scaling

Update resource limits in `infra/k8s/deployment.yaml`:

```yaml
resources:
  requests:
    memory: "4Gi"
    cpu: "2000m"
    nvidia.com/gpu: 1
  limits:
    memory: "8Gi"
    cpu: "4000m"
    nvidia.com/gpu: 1
```

## 🛠️ Troubleshooting

### Common Issues

**GPU not detected**
```bash
# Check NVIDIA drivers
nvidia-smi

# Verify Docker GPU support
docker run --rm --gpus all nvidia/cuda:11.8-base-ubuntu20.04 nvidia-smi
```

**Redis connection issues**
```bash
# Check Redis connectivity
redis-cli ping

# Check Docker network
docker network ls
docker network inspect deploy-ai-build_deploy-ai-network
```

**High memory usage**
```bash
# Monitor memory usage
docker stats

# Clear model cache
curl -X DELETE http://localhost:8000/api/v1/cache
```

### Logs

View service logs:

```bash
# API logs
docker-compose logs -f api

# Worker logs
docker-compose logs -f worker

# All services
docker-compose logs -f
```

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch: `git checkout -b feature-name`
3. Make changes and add tests
4. Run quality checks: `make lint test`
5. Submit a pull request

### Development Setup

```bash
# Install development dependencies
pip install -r requirements-dev.txt

# Install pre-commit hooks
pre-commit install

# Run tests
make test

# Format code
make format
```

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🆘 Support

- **Documentation**: [https://docs.deploy-ai.com](https://docs.deploy-ai.com)
- **Issues**: [GitHub Issues](https://github.com/your-org/deploy-ai-build/issues)
- **Discussions**: [GitHub Discussions](https://github.com/your-org/deploy-ai-build/discussions)
- **Slack**: [Deploy.ai Community](https://deploy-ai.slack.com)

## 📚 Additional Resources

- [API Documentation](http://localhost:8000/docs)
- [Architecture Deep Dive](docs/architecture.md)
- [Deployment Guide](docs/deployment.md)
- [Performance Tuning](docs/performance.md)
- [Troubleshooting Guide](docs/troubleshooting.md)

---

**Deploy.ai** - Empowering LLM deployment at scale 🚀
