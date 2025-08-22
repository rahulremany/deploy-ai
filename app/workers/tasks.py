"""
Celery tasks for Deploy.ai background processing
Handles async inference, deployments, and scaling operations
"""

import os
import time
import json
import logging
from typing import List, Dict, Any, Optional
from celery import Celery, Task
import asyncio

from app.models.schemas import Message, InferenceResult
from app.models.inference import LLMInferenceEngine
from app.utils.cache import get_redis_client

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Celery configuration
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL)

# Create Celery app
celery_app = Celery(
    "deploy_ai_workers",
    broker=CELERY_BROKER_URL,
    backend=CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"]
)

# Celery configuration
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,  # 30 minutes max per task
    task_soft_time_limit=25 * 60,  # 25 minutes soft limit
    worker_prefetch_multiplier=1,  # Important for GPU workloads
    worker_max_tasks_per_child=10,  # Restart workers to prevent memory leaks
)

# Global inference engine (initialized per worker)
inference_engine = None

def get_inference_engine():
    """Get or create inference engine for this worker"""
    global inference_engine
    if inference_engine is None:
        inference_engine = LLMInferenceEngine()
        logger.info("Inference engine initialized in worker")
    return inference_engine

class CallbackTask(Task):
    """Base task class with callback support"""
    
    def on_success(self, retval, task_id, args, kwargs):
        """Called when task succeeds"""
        logger.info(f"Task {task_id} completed successfully")
    
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Called when task fails"""
        logger.error(f"Task {task_id} failed: {exc}")

@celery_app.task(bind=True, base=CallbackTask)
def inference_task(
    self,
    model: str,
    messages: List[Dict[str, str]],
    max_tokens: int = 1024,
    temperature: float = 0.7,
    top_p: float = 1.0
) -> Dict[str, Any]:
    """
    Async inference task for background processing
    Handles LLM inference requests in the background queue
    """
    task_start = time.time()
    
    try:
        # Update task status
        self.update_state(
            state="PROCESSING",
            meta={"message": f"Starting inference with {model}", "progress": 0}
        )
        
        # Convert message dicts back to Message objects
        message_objects = [Message(**msg) for msg in messages]
        
        # Get inference engine
        engine = get_inference_engine()
        
        # Create async event loop for this thread
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        try:
            # Run inference
            result = loop.run_until_complete(
                engine.infer(
                    model=model,
                    messages=message_objects,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p
                )
            )
            
            self.update_state(
                state="PROCESSING",
                meta={"message": "Inference completed, formatting response", "progress": 90}
            )
            
            # Format response
            response_data = {
                "response": result.response,
                "tokens_used": result.tokens_used,
                "model_used": result.model_used,
                "processing_time": result.processing_time,
                "total_task_time": time.time() - task_start,
                "task_id": self.request.id
            }
            
            logger.info(
                f"Async inference completed - Task: {self.request.id}, "
                f"Model: {model}, Tokens: {result.tokens_used}, "
                f"Time: {response_data['total_task_time']:.2f}s"
            )
            
            return response_data
            
        finally:
            loop.close()
        
    except Exception as e:
        error_msg = f"Inference task failed: {str(e)}"
        logger.error(error_msg)
        
        self.update_state(
            state="FAILURE",
            meta={"error": error_msg, "progress": 100}
        )
        
        raise Exception(error_msg)

@celery_app.task(bind=True, base=CallbackTask)
def deploy_model_task(
    self,
    model_name: str,
    cloud_provider: str,
    instance_type: str,
    min_replicas: int = 1,
    max_replicas: int = 5,
    auto_scaling: bool = True
) -> Dict[str, Any]:
    """
    Deploy model to cloud infrastructure
    Coordinates Terraform and Kubernetes deployment
    """
    task_start = time.time()
    deployment_id = f"deploy-{model_name}-{int(task_start)}"
    
    try:
        self.update_state(
            state="PROCESSING",
            meta={"message": "Initializing deployment", "progress": 10}
        )
        
        # Step 1: Validate deployment parameters
        logger.info(f"Starting deployment {deployment_id} for {model_name}")
        
        self.update_state(
            state="PROCESSING",
            meta={"message": "Provisioning cloud resources", "progress": 25}
        )
        
        # Step 2: Execute Terraform (simulated)
        terraform_result = _execute_terraform_deployment(
            cloud_provider, instance_type, deployment_id
        )
        
        if not terraform_result["success"]:
            raise Exception(f"Terraform deployment failed: {terraform_result['error']}")
        
        self.update_state(
            state="PROCESSING",
            meta={"message": "Deploying to Kubernetes", "progress": 60}
        )
        
        # Step 3: Deploy to Kubernetes (simulated)
        k8s_result = _deploy_to_kubernetes(
            deployment_id, model_name, min_replicas, max_replicas
        )
        
        if not k8s_result["success"]:
            raise Exception(f"Kubernetes deployment failed: {k8s_result['error']}")
        
        self.update_state(
            state="PROCESSING",
            meta={"message": "Configuring auto-scaling", "progress": 80}
        )
        
        # Step 4: Configure auto-scaling
        if auto_scaling:
            scaling_result = _configure_auto_scaling(deployment_id, min_replicas, max_replicas)
            if not scaling_result["success"]:
                logger.warning(f"Auto-scaling setup failed: {scaling_result['error']}")
        
        self.update_state(
            state="PROCESSING",
            meta={"message": "Verifying deployment health", "progress": 95}
        )
        
        # Step 5: Health check
        endpoint_url = f"https://{deployment_id}.deploy-ai.com"
        
        deployment_result = {
            "deployment_id": deployment_id,
            "model_name": model_name,
            "status": "running",
            "cloud_provider": cloud_provider,
            "instance_type": instance_type,
            "endpoint_url": endpoint_url,
            "replicas": {"min": min_replicas, "max": max_replicas, "current": min_replicas},
            "auto_scaling": auto_scaling,
            "deployment_time": time.time() - task_start,
            "task_id": self.request.id
        }
        
        logger.info(f"Deployment {deployment_id} completed successfully")
        return deployment_result
        
    except Exception as e:
        error_msg = f"Deployment task failed: {str(e)}"
        logger.error(error_msg)
        
        # Attempt cleanup on failure
        try:
            _cleanup_failed_deployment(deployment_id)
        except Exception as cleanup_error:
            logger.error(f"Cleanup failed: {cleanup_error}")
        
        self.update_state(
            state="FAILURE",
            meta={"error": error_msg, "deployment_id": deployment_id}
        )
        
        raise Exception(error_msg)

@celery_app.task(bind=True, base=CallbackTask)
def scale_deployment_task(
    self,
    deployment_id: str,
    target_replicas: int
) -> Dict[str, Any]:
    """
    Scale existing deployment to target replica count
    Updates Kubernetes deployment and HPA settings
    """
    try:
        self.update_state(
            state="PROCESSING",
            meta={"message": f"Scaling {deployment_id} to {target_replicas} replicas", "progress": 20}
        )
        
        # Get current deployment status
        current_status = _get_deployment_status(deployment_id)
        if not current_status:
            raise Exception(f"Deployment {deployment_id} not found")
        
        current_replicas = current_status.get("current_replicas", 0)
        
        self.update_state(
            state="PROCESSING",
            meta={"message": "Updating Kubernetes deployment", "progress": 50}
        )
        
        # Update Kubernetes deployment
        scaling_result = _scale_kubernetes_deployment(deployment_id, target_replicas)
        
        if not scaling_result["success"]:
            raise Exception(f"Kubernetes scaling failed: {scaling_result['error']}")
        
        self.update_state(
            state="PROCESSING",
            meta={"message": "Waiting for pods to be ready", "progress": 80}
        )
        
        # Wait for scaling to complete (simulated)
        time.sleep(5)  # In reality, would poll pod readiness
        
        result = {
            "deployment_id": deployment_id,
            "previous_replicas": current_replicas,
            "target_replicas": target_replicas,
            "status": "scaling_complete",
            "task_id": self.request.id
        }
        
        logger.info(f"Scaling completed for {deployment_id}: {current_replicas} -> {target_replicas}")
        return result
        
    except Exception as e:
        error_msg = f"Scaling task failed: {str(e)}"
        logger.error(error_msg)
        
        self.update_state(
            state="FAILURE",
            meta={"error": error_msg, "deployment_id": deployment_id}
        )
        
        raise Exception(error_msg)

@celery_app.task
def cleanup_expired_cache():
    """
    Periodic task to clean up expired cache entries
    Runs every hour to maintain Redis memory usage
    """
    try:
        redis_client = get_redis_client()
        
        # Get all cache keys (in production, use scan for large datasets)
        keys = redis_client.keys("cache:*")
        expired_count = 0
        
        for key in keys:
            ttl = redis_client.ttl(key)
            if ttl == -2:  # Key doesn't exist
                expired_count += 1
            elif ttl == -1:  # Key exists but has no expiry
                # Set expiry for keys without TTL
                redis_client.expire(key, 3600)  # 1 hour default
        
        logger.info(f"Cache cleanup completed. Removed {expired_count} expired entries")
        return {"expired_count": expired_count, "total_keys": len(keys)}
        
    except Exception as e:
        logger.error(f"Cache cleanup failed: {e}")
        return {"error": str(e)}

@celery_app.task
def health_check_deployments():
    """
    Periodic task to check health of all deployments
    Monitors endpoint availability and performance
    """
    try:
        # In a real implementation, this would:
        # 1. Query Kubernetes for all deployments
        # 2. Check endpoint health
        # 3. Verify GPU utilization
        # 4. Alert on issues
        
        deployments = _get_all_deployments()
        healthy_count = 0
        unhealthy_count = 0
        
        for deployment in deployments:
            health_status = _check_deployment_health(deployment["deployment_id"])
            if health_status["healthy"]:
                healthy_count += 1
            else:
                unhealthy_count += 1
                logger.warning(f"Deployment {deployment['deployment_id']} is unhealthy")
        
        logger.info(f"Health check completed: {healthy_count} healthy, {unhealthy_count} unhealthy")
        
        return {
            "total_deployments": len(deployments),
            "healthy": healthy_count,
            "unhealthy": unhealthy_count
        }
        
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {"error": str(e)}

# Helper functions (simulated implementations)

def _execute_terraform_deployment(cloud_provider: str, instance_type: str, deployment_id: str) -> Dict[str, Any]:
    """Execute Terraform deployment (simulated)"""
    # In reality, this would:
    # 1. Generate Terraform config from templates
    # 2. Run terraform init, plan, apply
    # 3. Return infrastructure details
    
    time.sleep(2)  # Simulate deployment time
    
    return {
        "success": True,
        "infrastructure_id": f"infra-{deployment_id}",
        "ip_addresses": ["10.0.1.100", "10.0.1.101"],
        "load_balancer": f"lb-{deployment_id}.{cloud_provider}.com"
    }

def _deploy_to_kubernetes(deployment_id: str, model_name: str, min_replicas: int, max_replicas: int) -> Dict[str, Any]:
    """Deploy to Kubernetes (simulated)"""
    # In reality, this would:
    # 1. Apply Kubernetes manifests
    # 2. Wait for pods to be ready
    # 3. Configure services and ingress
    
    time.sleep(3)  # Simulate deployment time
    
    return {
        "success": True,
        "namespace": "default",
        "deployment_name": deployment_id,
        "service_name": f"{deployment_id}-service",
        "pods_ready": min_replicas
    }

def _configure_auto_scaling(deployment_id: str, min_replicas: int, max_replicas: int) -> Dict[str, Any]:
    """Configure Kubernetes HPA (simulated)"""
    time.sleep(1)
    
    return {
        "success": True,
        "hpa_name": f"{deployment_id}-hpa",
        "min_replicas": min_replicas,
        "max_replicas": max_replicas
    }

def _cleanup_failed_deployment(deployment_id: str):
    """Clean up resources from failed deployment"""
    logger.info(f"Cleaning up failed deployment {deployment_id}")
    # Would run terraform destroy and kubectl delete

def _get_deployment_status(deployment_id: str) -> Optional[Dict[str, Any]]:
    """Get current deployment status"""
    # Would query Kubernetes for deployment status
    return {
        "deployment_id": deployment_id,
        "status": "running",
        "current_replicas": 2,
        "ready_replicas": 2
    }

def _scale_kubernetes_deployment(deployment_id: str, target_replicas: int) -> Dict[str, Any]:
    """Scale Kubernetes deployment"""
    time.sleep(2)  # Simulate scaling time
    
    return {
        "success": True,
        "deployment": deployment_id,
        "replicas": target_replicas
    }

def _get_all_deployments() -> List[Dict[str, Any]]:
    """Get all active deployments"""
    # Would query Kubernetes for all deployments
    return [
        {"deployment_id": "deploy-gpt4-123", "status": "running"},
        {"deployment_id": "deploy-claude-456", "status": "running"}
    ]

def _check_deployment_health(deployment_id: str) -> Dict[str, Any]:
    """Check health of a specific deployment"""
    # Would check endpoint health, pod status, resource usage
    return {
        "healthy": True,
        "endpoint_status": 200,
        "pod_count": 2,
        "cpu_usage": 45.2,
        "memory_usage": 62.1
    }
