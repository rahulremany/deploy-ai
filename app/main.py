"""
Deploy.ai - AI Model Control Platform (MCP)
Main FastAPI application entry point for LLM deployment automation
"""

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Dict, Any

from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
import uvicorn

from app.api.rest_endpoints import router as rest_router
from app.api.websocket_endpoints import router as ws_router
from app.utils.cache import get_redis_client, get_async_redis_client
from app.models.schemas import HealthCheck, MetricsResponse
from app.monitoring.dashboard import MetricsCollector, get_dashboard_html

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Global metrics collector
metrics_collector = MetricsCollector()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle application startup and shutdown"""
    # Startup
    logger.info("Starting Deploy.ai LLM Control Platform...")
    
    # Initialize Redis connection
    redis_client = await get_async_redis_client()
    await redis_client.ping()
    logger.info("Redis connection established")
    
    # Start metrics collection
    metrics_collector.start()
    logger.info("Metrics collection started")
    
    # Warm up GPU if available
    try:
        from app.models.inference import warm_up_gpu
        await warm_up_gpu()
        logger.info("GPU warmed up successfully")
    except ImportError:
        logger.info("GPU warmup skipped - CUDA not available")
    
    yield
    
    # Shutdown
    logger.info("Shutting down Deploy.ai...")
    metrics_collector.stop()
    await redis_client.close()

# Create FastAPI app
app = FastAPI(
    title="Deploy.ai LLM Control Platform",
    description="Production-ready AI deployment automation platform",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan
)

# Add middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(GZipMiddleware, minimum_size=1000)

# Request timing middleware
@app.middleware("http")
async def add_timing_header(request: Request, call_next):
    """Add response timing and track metrics"""
    start_time = time.time()
    
    response = await call_next(request)
    
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    
    # Track metrics
    metrics_collector.record_request(
        method=request.method,
        endpoint=str(request.url.path),
        status_code=response.status_code,
        duration=process_time
    )
    
    return response

# Include routers
app.include_router(rest_router, prefix="/api/v1", tags=["inference"])
app.include_router(ws_router, prefix="/ws", tags=["websocket"])

@app.get("/health", response_model=HealthCheck)
async def health_check():
    """Health check endpoint for load balancers"""
    redis_client = get_redis_client()
    
    try:
        redis_client.ping()
        redis_status = "healthy"
    except Exception as e:
        logger.error(f"Redis health check failed: {e}")
        redis_status = "unhealthy"
    
    return HealthCheck(
        status="healthy",
        timestamp=time.time(),
        services={
            "redis": redis_status,
            "gpu": "available" if torch_available() else "unavailable"
        }
    )

@app.get("/metrics", response_model=MetricsResponse)
async def get_metrics():
    """Expose metrics for monitoring"""
    return MetricsResponse(
        request_count=metrics_collector.request_count,
        avg_response_time=metrics_collector.avg_response_time,
        error_rate=metrics_collector.error_rate,
        active_connections=metrics_collector.active_connections,
        gpu_utilization=metrics_collector.gpu_utilization,
        memory_usage=metrics_collector.memory_usage
    )

@app.get("/dashboard")
async def dashboard():
    """Serve the monitoring dashboard"""
    from fastapi.responses import HTMLResponse
    return HTMLResponse(content=get_dashboard_html())

@app.get("/")
async def root():
    """Root endpoint with API information"""
    return {
        "service": "Deploy.ai LLM Control Platform",
        "version": "1.0.0",
        "status": "running",
        "endpoints": {
            "health": "/health",
            "metrics": "/metrics",
            "docs": "/docs",
            "inference": "/api/v1/",
            "websocket": "/ws/"
        }
    }

def torch_available() -> bool:
    """Check if PyTorch with CUDA is available"""
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,  # Set to True for development
        workers=1,     # Use 1 worker with GPU workloads
        access_log=True,
        log_level="info"
    )
