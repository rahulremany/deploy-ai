"""
Pydantic schemas for Deploy.ai API request/response validation
Defines data models for LLM inference, deployments, and monitoring
"""

from typing import List, Optional, Dict, Any, Union, Literal
from enum import Enum
from datetime import datetime

from pydantic import BaseModel, Field, validator
import time

class MessageRole(str, Enum):
    """Message roles for chat-based models"""
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"

class Message(BaseModel):
    """Individual message in a conversation"""
    role: MessageRole
    content: str = Field(..., min_length=1, max_length=50000)
    
    class Config:
        use_enum_values = True

class InferenceRequest(BaseModel):
    """Request schema for LLM inference"""
    model: str = Field(..., description="Model identifier (e.g., 'gpt-4', 'claude-3-opus')")
    messages: List[Message] = Field(..., min_items=1, max_items=100)
    max_tokens: Optional[int] = Field(default=1024, ge=1, le=8192)
    temperature: Optional[float] = Field(default=0.7, ge=0.0, le=2.0)
    top_p: Optional[float] = Field(default=1.0, ge=0.0, le=1.0)
    stream: Optional[bool] = Field(default=False)
    skip_cache: Optional[bool] = Field(default=False)
    cache_ttl: Optional[int] = Field(default=3600, ge=60, le=86400)  # 1 min to 24 hours
    
    @validator('model')
    def validate_model(cls, v):
        valid_models = [
            'gpt-4', 'gpt-4-turbo', 'gpt-4-vision',
            'claude-3-opus', 'claude-3-sonnet', 'claude-3-haiku',
            'llama-2-70b', 'mixtral-8x7b'
        ]
        if v not in valid_models:
            raise ValueError(f"Model must be one of: {', '.join(valid_models)}")
        return v

class StreamingRequest(BaseModel):
    """Request schema for streaming inference"""
    model: str
    messages: List[Dict[str, str]]  # Simplified for WebSocket
    max_tokens: Optional[int] = 1024
    temperature: Optional[float] = 0.7
    top_p: Optional[float] = 1.0

class InferenceResponse(BaseModel):
    """Response schema for LLM inference"""
    request_id: str
    model: str
    response: str
    cached: bool = False
    processing_time: float
    tokens_used: int
    timestamp: float = Field(default_factory=time.time)

class BatchInferenceRequest(BaseModel):
    """Request schema for batch inference"""
    requests: List[InferenceRequest] = Field(..., min_items=1, max_items=100)
    
class ModelInfo(BaseModel):
    """Information about available models"""
    name: str
    provider: str  # openai, anthropic, meta, etc.
    type: Literal["text", "multimodal", "code"] = "text"
    max_tokens: int
    supports_streaming: bool = True
    cost_per_token: float  # USD per token

class CloudProvider(str, Enum):
    """Supported cloud providers"""
    AWS = "aws"
    GCP = "gcp"
    AZURE = "azure"

class InstanceType(str, Enum):
    """GPU instance types"""
    # AWS
    G4DN_XLARGE = "g4dn.xlarge"
    G4DN_2XLARGE = "g4dn.2xlarge"
    P3_2XLARGE = "p3.2xlarge"
    
    # GCP
    N1_STANDARD_4_T4 = "n1-standard-4-t4"
    N1_STANDARD_8_V100 = "n1-standard-8-v100"
    
    # Azure
    NC6S_V3 = "Standard_NC6s_v3"
    NC12S_V3 = "Standard_NC12s_v3"

class DeploymentRequest(BaseModel):
    """Request schema for model deployment"""
    model_name: str = Field(..., description="Name of the model to deploy")
    cloud_provider: CloudProvider
    instance_type: InstanceType
    region: Optional[str] = Field(default="us-west-2")
    min_replicas: int = Field(default=1, ge=1, le=10)
    max_replicas: int = Field(default=5, ge=1, le=20)
    auto_scaling: bool = Field(default=True)
    environment_vars: Optional[Dict[str, str]] = Field(default_factory=dict)
    
    @validator('max_replicas')
    def validate_replicas(cls, v, values):
        if 'min_replicas' in values and v < values['min_replicas']:
            raise ValueError('max_replicas must be >= min_replicas')
        return v

class DeploymentStatus(str, Enum):
    """Deployment status values"""
    PENDING = "pending"
    DEPLOYING = "deploying"
    RUNNING = "running"
    SCALING = "scaling"
    FAILED = "failed"
    TERMINATING = "terminating"

class DeploymentResponse(BaseModel):
    """Response schema for deployment operations"""
    deployment_id: str
    model_name: str
    status: DeploymentStatus
    cloud_provider: CloudProvider
    endpoint_url: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    task_id: Optional[str] = None

class ScalingRequest(BaseModel):
    """Request schema for scaling operations"""
    deployment_id: str
    target_replicas: int = Field(..., ge=0, le=20)

class HealthCheck(BaseModel):
    """Health check response schema"""
    status: Literal["healthy", "degraded", "unhealthy"] = "healthy"
    timestamp: float = Field(default_factory=time.time)
    services: Dict[str, str] = Field(default_factory=dict)

class MetricsResponse(BaseModel):
    """Metrics response schema"""
    request_count: int = 0
    avg_response_time: float = 0.0
    error_rate: float = 0.0
    active_connections: int = 0
    gpu_utilization: Optional[float] = None
    memory_usage: Optional[float] = None
    timestamp: float = Field(default_factory=time.time)

class InferenceResult(BaseModel):
    """Internal schema for inference engine results"""
    response: str
    tokens_used: int
    model_used: str
    processing_time: float
    
class CacheEntry(BaseModel):
    """Schema for Redis cache entries"""
    response: str
    tokens_used: int
    model: str
    timestamp: float
    ttl: int

class SystemEvent(BaseModel):
    """Schema for system events"""
    event_type: Literal["deployment", "scaling", "error", "alert"]
    severity: Literal["info", "warning", "error", "critical"] = "info"
    message: str
    deployment_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)

class GPUMetrics(BaseModel):
    """GPU utilization metrics"""
    gpu_id: int
    utilization_percent: float = Field(..., ge=0, le=100)
    memory_used_mb: float
    memory_total_mb: float
    temperature_celsius: Optional[float] = None
    power_draw_watts: Optional[float] = None

class NodeMetrics(BaseModel):
    """Infrastructure node metrics"""
    node_id: str
    cpu_percent: float = Field(..., ge=0, le=100)
    memory_percent: float = Field(..., ge=0, le=100)
    disk_percent: float = Field(..., ge=0, le=100)
    network_in_mbps: float
    network_out_mbps: float
    gpu_metrics: Optional[List[GPUMetrics]] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)

class DeploymentMetrics(BaseModel):
    """Deployment-specific metrics"""
    deployment_id: str
    active_replicas: int
    target_replicas: int
    requests_per_second: float
    avg_latency_ms: float
    error_rate: float
    cpu_usage: float
    memory_usage: float
    gpu_usage: Optional[float] = None
    last_scaled: Optional[datetime] = None

# Error response schemas
class ErrorResponse(BaseModel):
    """Standard error response"""
    error: str
    message: str
    timestamp: float = Field(default_factory=time.time)
    request_id: Optional[str] = None

class ValidationErrorResponse(BaseModel):
    """Validation error response"""
    error: str = "validation_error"
    details: List[Dict[str, Any]]
    timestamp: float = Field(default_factory=time.time)
