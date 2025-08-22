"""
REST API endpoints for Deploy.ai LLM inference
Handles synchronous model inference requests with caching and validation
"""

import time
import hashlib
import json
from typing import Optional, Dict, Any, List
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Header
from fastapi.security import HTTPBearer
import asyncio

from app.models.schemas import (
    InferenceRequest, InferenceResponse, BatchInferenceRequest,
    ModelInfo, DeploymentRequest, DeploymentResponse, ScalingRequest
)
from app.models.inference import LLMInferenceEngine
from app.utils.cache import get_redis_client, get_async_redis_client, cache_key_for_request
from app.utils.router import ModelRouter
from app.workers.tasks import inference_task, deploy_model_task, scale_deployment_task

router = APIRouter()
security = HTTPBearer()

# Initialize components
llm_engine = LLMInferenceEngine()
model_router = ModelRouter()

def get_api_key(authorization: str = Header(None)) -> str:
    """Extract and validate API key from Authorization header"""
    if not authorization:
        raise HTTPException(status_code=401, detail="API key required")
    
    try:
        scheme, token = authorization.split()
        if scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Invalid authentication scheme")
        return token
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid authorization header format")

async def validate_api_key(api_key: str = Depends(get_api_key)) -> str:
    """Validate API key - placeholder for real auth"""
    # In production, validate against database or external service
    valid_keys = ["sk-deploy-ai-dev", "sk-deploy-ai-prod"]
    if api_key not in valid_keys:
        raise HTTPException(status_code=401, detail="Invalid API key")
    return api_key

@router.post("/inference", response_model=InferenceResponse)
async def create_inference(
    request: InferenceRequest,
    background_tasks: BackgroundTasks,
    api_key: str = Depends(validate_api_key)
):
    """
    Synchronous inference endpoint with caching
    Returns cached results if available, otherwise performs inference
    """
    start_time = time.time()
    request_id = str(uuid4())
    
    # Generate cache key
    cache_key = cache_key_for_request(request)
    redis_client = await get_async_redis_client()
    
    try:
        # Check cache first
        cached_result = await redis_client.get(cache_key)
        if cached_result and not request.skip_cache:
            cached_data = json.loads(cached_result)
            return InferenceResponse(
                request_id=request_id,
                model=request.model,
                response=cached_data["response"],
                cached=True,
                processing_time=time.time() - start_time,
                tokens_used=cached_data.get("tokens_used", 0)
            )
        
        # Route to appropriate model
        target_model = model_router.route_request(request)
        
        # Perform inference
        result = await llm_engine.infer(
            model=target_model,
            messages=request.messages,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            top_p=request.top_p
        )
        
        # Cache result
        if not request.skip_cache:
            cache_data = {
                "response": result.response,
                "tokens_used": result.tokens_used,
                "timestamp": time.time()
            }
            await redis_client.setex(
                cache_key, 
                request.cache_ttl or 3600,  # 1 hour default
                json.dumps(cache_data)
            )
        
        return InferenceResponse(
            request_id=request_id,
            model=target_model,
            response=result.response,
            cached=False,
            processing_time=time.time() - start_time,
            tokens_used=result.tokens_used
        )
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Inference failed: {str(e)}"
        )

@router.post("/inference/batch", response_model=List[InferenceResponse])
async def batch_inference(
    request: BatchInferenceRequest,
    api_key: str = Depends(validate_api_key)
):
    """
    Batch inference endpoint for multiple requests
    Processes requests concurrently for better throughput
    """
    if len(request.requests) > 100:  # Limit batch size
        raise HTTPException(
            status_code=400,
            detail="Batch size too large. Maximum 100 requests allowed."
        )
    
    # Process requests concurrently
    tasks = []
    for req in request.requests:
        task = create_inference(req, BackgroundTasks(), api_key)
        tasks.append(task)
    
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    # Handle any exceptions
    responses = []
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            responses.append(InferenceResponse(
                request_id=str(uuid4()),
                model=request.requests[i].model,
                response=f"Error: {str(result)}",
                cached=False,
                processing_time=0.0,
                tokens_used=0
            ))
        else:
            responses.append(result)
    
    return responses

@router.post("/inference/async")
async def async_inference(
    request: InferenceRequest,
    api_key: str = Depends(validate_api_key)
):
    """
    Asynchronous inference using Celery task queue
    Returns task ID for status polling
    """
    try:
        # Submit to Celery worker
        task = inference_task.delay(
            model=request.model,
            messages=[msg.dict() for msg in request.messages],
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            top_p=request.top_p
        )
        
        return {
            "task_id": task.id,
            "status": "pending",
            "message": "Inference task submitted successfully"
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to submit async task: {str(e)}"
        )

@router.get("/inference/status/{task_id}")
async def get_task_status(
    task_id: str,
    api_key: str = Depends(validate_api_key)
):
    """Check status of asynchronous inference task"""
    from celery.result import AsyncResult
    
    try:
        task_result = AsyncResult(task_id)
        
        if task_result.state == 'PENDING':
            response = {
                'task_id': task_id,
                'state': task_result.state,
                'status': 'Task is waiting to be processed'
            }
        elif task_result.state == 'SUCCESS':
            response = {
                'task_id': task_id,
                'state': task_result.state,
                'result': task_result.result
            }
        elif task_result.state == 'FAILURE':
            # Handle task failure properly
            error_msg = "Task failed"
            try:
                if hasattr(task_result, 'info') and task_result.info:
                    if isinstance(task_result.info, dict):
                        error_msg = task_result.info.get('message', str(task_result.info))
                    else:
                        error_msg = str(task_result.info)
            except Exception:
                error_msg = "Task failed with unknown error"
                
            response = {
                'task_id': task_id,
                'state': task_result.state,
                'error': error_msg
            }
        else:
            # Handle other states (PROGRESS, RETRY, etc.)
            response = {
                'task_id': task_id,
                'state': task_result.state,
                'status': f'Task is in {task_result.state} state'
            }
    
    except Exception as e:
        # Catch any Celery backend errors
        response = {
            'task_id': task_id,
            'state': 'ERROR',
            'error': f'Unable to retrieve task status: {str(e)}'
        }
    
    return response

@router.get("/models", response_model=List[ModelInfo])
async def list_models(api_key: str = Depends(validate_api_key)):
    """List available models and their capabilities"""
    return [
        ModelInfo(
            name="gpt-4",
            provider="openai",
            type="text",
            max_tokens=4096,
            supports_streaming=True,
            cost_per_token=0.00003
        ),
        ModelInfo(
            name="gpt-4-vision",
            provider="openai", 
            type="multimodal",
            max_tokens=4096,
            supports_streaming=True,
            cost_per_token=0.00003
        ),
        ModelInfo(
            name="claude-3-opus",
            provider="anthropic",
            type="text",
            max_tokens=4096,
            supports_streaming=True,
            cost_per_token=0.000015
        )
    ]

@router.post("/deploy", response_model=DeploymentResponse)
async def deploy_model(
    request: DeploymentRequest,
    api_key: str = Depends(validate_api_key)
):
    """
    Deploy a new model instance to cloud infrastructure
    Uses Terraform and Kubernetes for deployment
    """
    try:
        # Submit deployment task
        task = deploy_model_task.delay(
            model_name=request.model_name,
            cloud_provider=request.cloud_provider,
            instance_type=request.instance_type,
            min_replicas=request.min_replicas,
            max_replicas=request.max_replicas,
            auto_scaling=request.auto_scaling
        )
        
        return DeploymentResponse(
            deployment_id=str(uuid4()),
            model_name=request.model_name,
            status="deploying",
            cloud_provider=request.cloud_provider,
            endpoint_url=None,  # Will be populated when deployment completes
            task_id=task.id
        )
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Deployment failed: {str(e)}"
        )

@router.post("/scale")
async def scale_deployment(
    request: ScalingRequest,
    api_key: str = Depends(validate_api_key)
):
    """Scale existing deployment up or down"""
    try:
        task = scale_deployment_task.delay(
            deployment_id=request.deployment_id,
            target_replicas=request.target_replicas
        )
        
        return {
            "deployment_id": request.deployment_id,
            "target_replicas": request.target_replicas,
            "status": "scaling",
            "task_id": task.id
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Scaling failed: {str(e)}"
        )

@router.delete("/deploy/{deployment_id}")
async def teardown_deployment(
    deployment_id: str,
    api_key: str = Depends(validate_api_key)
):
    """Teardown a model deployment and clean up resources"""
    try:
        # In a real implementation, this would:
        # 1. Stop Kubernetes deployment
        # 2. Destroy Terraform resources
        # 3. Clean up any persistent storage
        
        return {
            "deployment_id": deployment_id,
            "status": "terminating",
            "message": "Deployment teardown initiated"
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Teardown failed: {str(e)}"
        )
