# Deploy.ai Multi-stage Docker build for GPU-enabled LLM inference
# Supports both CPU and GPU environments with optimized layers

# Base image with CUDA support for GPU inference
FROM nvidia/cuda:11.8-devel-ubuntu20.04 AS gpu-base

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Install system dependencies
RUN apt-get update && apt-get install -y \
    python3.9 \
    python3.9-dev \
    python3-pip \
    git \
    curl \
    wget \
    build-essential \
    pkg-config \
    libhdf5-dev \
    && rm -rf /var/lib/apt/lists/*

# Create symlink for python
RUN ln -s /usr/bin/python3.9 /usr/bin/python

# Upgrade pip
RUN python -m pip install --upgrade pip

# CPU-only base for development/testing
FROM python:3.9-slim AS cpu-base

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y \
    git \
    curl \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Choose base based on build argument
ARG GPU_ENABLED=false
FROM cpu-base AS base

# Set working directory
WORKDIR /app

# Copy requirements first for better Docker layer caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Install PyTorch with appropriate CUDA support
ARG GPU_ENABLED=true
RUN if [ "$GPU_ENABLED" = "true" ]; then \
        pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118; \
    else \
        pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu; \
    fi

# Install additional ML libraries
RUN pip install \
    transformers==4.35.0 \
    accelerate==0.24.0 \
    bitsandbytes==0.41.0 \
    sentencepiece==0.1.99

# Create non-root user for security
RUN groupadd -r deploy-ai && useradd -r -g deploy-ai -m deploy-ai

# Create application directories
RUN mkdir -p /app/models /app/logs /app/cache && \
    chown -R deploy-ai:deploy-ai /app

# Copy application code
COPY --chown=deploy-ai:deploy-ai app/ ./app/
COPY --chown=deploy-ai:deploy-ai docker/entrypoint.sh ./
COPY --chown=deploy-ai:deploy-ai ../.env ./.env

# Make entrypoint executable
RUN chmod +x entrypoint.sh

# Switch to non-root user
USER deploy-ai

# Expose ports
EXPOSE 8000 8001 8080

# Health check
HEALTHCHECK --interval=30s --timeout=30s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Set entrypoint
ENTRYPOINT ["./entrypoint.sh"]

# Default command (can be overridden)
CMD ["api"]

# Multi-stage build for different services
FROM base AS api-server
CMD ["api"]

FROM base AS celery-worker
CMD ["worker"]

FROM base AS celery-beat
CMD ["beat"]

FROM base AS monitoring-dashboard
CMD ["monitoring"]

# Production optimized image
FROM base AS production

# Copy production configuration
COPY --chown=deploy-ai:deploy-ai docker/env.example ./.env

# Optimize Python for production
ENV PYTHONOPTIMIZE=1
ENV PYTHONPATH=/app

# Use production WSGI server
RUN pip install gunicorn[gevent]==21.2.0

CMD ["gunicorn", "app.main:app", "-w", "4", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--timeout", "120", "--keep-alive", "5"]
