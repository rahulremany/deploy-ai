#!/bin/bash
# Deploy.ai Docker entrypoint script
# Handles different service types and environment setup

set -e

# Default values
SERVICE_TYPE=${1:-api}
LOG_LEVEL=${LOG_LEVEL:-info}
WORKERS=${WORKERS:-1}

# Setup logging
setup_logging() {
    mkdir -p /app/logs
    exec > >(tee -a /app/logs/deploy-ai.log)
    exec 2>&1
    echo "$(date): Starting Deploy.ai service: $SERVICE_TYPE"
}

# Wait for Redis to be available
wait_for_redis() {
    echo "Waiting for Redis to be available..."
    
    until python -c "
import redis
import os
import sys
try:
    r = redis.from_url(os.getenv('REDIS_URL', 'redis://redis:6379/0'))
    r.ping()
    print('Redis is available')
    sys.exit(0)
except Exception as e:
    print(f'Redis not available: {e}')
    sys.exit(1)
"; do
        echo "Redis is unavailable - sleeping"
        sleep 2
    done
}

# Setup GPU environment if available
setup_gpu() {
    if [ "${GPU_ENABLED:-false}" = "true" ]; then
        echo "Setting up GPU environment..."
        
        # Check if NVIDIA runtime is available
        if command -v nvidia-smi >/dev/null 2>&1; then
            echo "GPU detected:"
            nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
            
            # Set GPU memory growth to avoid OOM
            export TF_FORCE_GPU_ALLOW_GROWTH=true
            export CUDA_DEVICE_ORDER=PCI_BUS_ID
            
        else
            echo "Warning: GPU enabled but nvidia-smi not found"
            export GPU_ENABLED=false
        fi
    else
        echo "Running in CPU mode"
        export CUDA_VISIBLE_DEVICES=""
    fi
}

# Download and cache model weights
cache_models() {
    echo "Caching model weights..."
    python -c "
import os
from transformers import AutoTokenizer, AutoModelForCausalLM
import torch

models_to_cache = [
    'microsoft/DialoGPT-medium',
    'microsoft/DialoGPT-small'
]

cache_dir = '/app/models'
os.makedirs(cache_dir, exist_ok=True)

for model_name in models_to_cache:
    try:
        print(f'Downloading {model_name}...')
        tokenizer = AutoTokenizer.from_pretrained(model_name, cache_dir=cache_dir)
        model = AutoModelForCausalLM.from_pretrained(
            model_name, 
            cache_dir=cache_dir,
            torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32
        )
        print(f'Cached {model_name} successfully')
    except Exception as e:
        print(f'Failed to cache {model_name}: {e}')
"
}

# Run database migrations (if any)
run_migrations() {
    echo "Running database migrations..."
    # Add migration commands here if using a database
    echo "No migrations to run"
}

# Start the appropriate service
start_service() {
    case $SERVICE_TYPE in
        "api")
            echo "Starting FastAPI server..."
            exec python -m uvicorn app.main:app \
                --host 0.0.0.0 \
                --port 8000 \
                --workers ${WORKERS} \
                --log-level ${LOG_LEVEL} \
                --access-log \
                --use-colors
            ;;
        
        "worker")
            echo "Starting Celery worker..."
            exec python -m celery -A app.workers.tasks worker \
                --loglevel=${LOG_LEVEL} \
                --concurrency=${WORKERS:-2} \
                --prefetch-multiplier=1 \
                --max-tasks-per-child=10
            ;;
        
        "beat")
            echo "Starting Celery beat scheduler..."
            exec python -m celery -A app.workers.tasks beat \
                --loglevel=${LOG_LEVEL} \
                --schedule=/tmp/celerybeat-schedule
            ;;
        
        "monitoring")
            echo "Starting monitoring dashboard..."
            exec python -m app.monitoring.dashboard
            ;;
        
        "flower")
            echo "Starting Flower monitoring..."
            exec python -m celery -A app.workers.tasks flower \
                --port=5555 \
                --broker=${CELERY_BROKER_URL:-redis://redis:6379/0}
            ;;
        
        "shell")
            echo "Starting interactive shell..."
            exec python -c "
import sys
sys.path.insert(0, '/app')
from app.main import app
from app.models.inference import LLMInferenceEngine
from app.utils.cache import get_redis_client
print('Deploy.ai shell - Available objects: app, LLMInferenceEngine, get_redis_client')
"
            ;;
        
        "test")
            echo "Running tests..."
            exec python -m pytest tests/ -v
            ;;
        
        *)
            echo "Unknown service type: $SERVICE_TYPE"
            echo "Available types: api, worker, beat, monitoring, flower, shell, test"
            exit 1
            ;;
    esac
}

# Pre-start hooks
pre_start_hooks() {
    echo "Running pre-start hooks..."
    
    # Wait for dependencies
    if [ "$SERVICE_TYPE" != "shell" ]; then
        wait_for_redis
    fi
    
    # Setup GPU if needed
    setup_gpu
    
    # Cache models for workers and API servers
    if [ "$SERVICE_TYPE" = "api" ] || [ "$SERVICE_TYPE" = "worker" ]; then
        if [ "${CACHE_MODELS_ON_START:-false}" = "true" ]; then
            cache_models
        fi
    fi
    
    # Run migrations
    if [ "$SERVICE_TYPE" = "api" ]; then
        run_migrations
    fi
}

# Signal handlers for graceful shutdown
cleanup() {
    echo "Received shutdown signal, cleaning up..."
    
    # Stop background processes
    if [ -n "$BACKGROUND_PID" ]; then
        kill $BACKGROUND_PID 2>/dev/null || true
    fi
    
    # Cleanup temporary files
    rm -f /tmp/celerybeat-schedule*
    
    echo "Cleanup completed"
    exit 0
}

# Trap signals
trap cleanup SIGTERM SIGINT

# Main execution
main() {
    setup_logging
    
    # Load environment variables from .env file if it exists
    if [ -f "/app/.env" ]; then
        echo "Loading environment variables from .env file..."
        export $(cat /app/.env | grep -v '^#' | xargs)
    fi
    
    echo "Deploy.ai Entrypoint"
    echo "Service Type: $SERVICE_TYPE"
    echo "Log Level: $LOG_LEVEL"
    echo "Workers: $WORKERS"
    echo "GPU Enabled: ${GPU_ENABLED:-false}"
    echo "Environment: ${ENVIRONMENT:-development}"
    
    # Run pre-start hooks
    pre_start_hooks
    
    # Start the service
    start_service
}

# Execute main function
main "$@"
