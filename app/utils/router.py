"""
Model routing utilities for Deploy.ai
Handles intelligent routing of requests to optimal model endpoints
"""

import logging
import time
import random
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from enum import Enum

from app.models.schemas import InferenceRequest

logger = logging.getLogger(__name__)

class LoadBalancingStrategy(Enum):
    """Load balancing strategies"""
    ROUND_ROBIN = "round_robin"
    LEAST_CONNECTIONS = "least_connections"
    RESPONSE_TIME = "response_time"
    RANDOM = "random"

@dataclass
class ModelEndpoint:
    """Model endpoint configuration"""
    endpoint_id: str
    model_name: str
    provider: str
    endpoint_url: str
    region: str
    instance_type: str
    status: str = "healthy"
    current_connections: int = 0
    avg_response_time: float = 0.0
    total_requests: int = 0
    error_count: int = 0
    last_health_check: float = 0.0
    capacity: int = 100  # Max concurrent requests
    priority: int = 1  # Higher number = higher priority

class ModelRouter:
    """
    Intelligent model routing with load balancing and failover
    Routes requests to optimal endpoints based on various strategies
    """
    
    def __init__(self):
        self.endpoints: Dict[str, List[ModelEndpoint]] = {}
        self.strategy = LoadBalancingStrategy.RESPONSE_TIME
        self.round_robin_counters: Dict[str, int] = {}
        self._initialize_endpoints()
    
    def _initialize_endpoints(self):
        """Initialize default model endpoints"""
        # GPT-4 endpoints
        self.endpoints["gpt-4"] = [
            ModelEndpoint(
                endpoint_id="gpt4-us-west-1",
                model_name="gpt-4",
                provider="openai",
                endpoint_url="https://api.openai.com/v1/chat/completions",
                region="us-west-1",
                instance_type="api",
                avg_response_time=2.5,
                priority=2
            ),
            ModelEndpoint(
                endpoint_id="gpt4-us-east-1",
                model_name="gpt-4",
                provider="openai",
                endpoint_url="https://api.openai.com/v1/chat/completions",
                region="us-east-1",
                instance_type="api",
                avg_response_time=2.8,
                priority=1
            )
        ]
        
        # Claude endpoints
        self.endpoints["claude-3-opus"] = [
            ModelEndpoint(
                endpoint_id="claude-us-west-1",
                model_name="claude-3-opus",
                provider="anthropic",
                endpoint_url="https://api.anthropic.com/v1/messages",
                region="us-west-1",
                instance_type="api",
                avg_response_time=3.2,
                priority=1
            )
        ]
        
        # Local GPU endpoints (deployed via our infrastructure)
        self.endpoints["llama-2-70b"] = [
            ModelEndpoint(
                endpoint_id="llama-gpu-1",
                model_name="llama-2-70b",
                provider="local",
                endpoint_url="http://llama-gpu-1.deploy-ai.internal:8000",
                region="us-west-2",
                instance_type="g4dn.xlarge",
                avg_response_time=1.8,
                capacity=10,
                priority=2
            ),
            ModelEndpoint(
                endpoint_id="llama-gpu-2",
                model_name="llama-2-70b",
                provider="local",
                endpoint_url="http://llama-gpu-2.deploy-ai.internal:8000",
                region="us-west-2",
                instance_type="g4dn.xlarge",
                avg_response_time=2.1,
                capacity=10,
                priority=1
            )
        ]
    
    def route_request(self, request: InferenceRequest) -> str:
        """
        Route request to optimal model endpoint
        Returns the selected model endpoint identifier
        """
        model_name = request.model
        
        # Get available endpoints for the model
        available_endpoints = self.get_healthy_endpoints(model_name)
        
        if not available_endpoints:
            logger.warning(f"No healthy endpoints available for model {model_name}")
            return model_name  # Fallback to original model name
        
        # Select endpoint based on strategy
        selected_endpoint = self._select_endpoint(available_endpoints, request)
        
        logger.debug(
            f"Routed {model_name} request to endpoint {selected_endpoint.endpoint_id} "
            f"(strategy: {self.strategy.value})"
        )
        
        return selected_endpoint.model_name
    
    def get_healthy_endpoints(self, model_name: str) -> List[ModelEndpoint]:
        """Get list of healthy endpoints for a model"""
        if model_name not in self.endpoints:
            return []
        
        healthy_endpoints = []
        current_time = time.time()
        
        for endpoint in self.endpoints[model_name]:
            # Check if endpoint is healthy
            if (endpoint.status == "healthy" and
                endpoint.current_connections < endpoint.capacity and
                endpoint.error_count < 10):  # Max 10 recent errors
                healthy_endpoints.append(endpoint)
            elif (current_time - endpoint.last_health_check) > 300:  # 5 minutes
                # Re-check endpoints that haven't been checked recently
                self._health_check_endpoint(endpoint)
                if endpoint.status == "healthy":
                    healthy_endpoints.append(endpoint)
        
        # Sort by priority (higher priority first)
        healthy_endpoints.sort(key=lambda x: x.priority, reverse=True)
        
        return healthy_endpoints
    
    def _select_endpoint(self, endpoints: List[ModelEndpoint], request: InferenceRequest) -> ModelEndpoint:
        """Select optimal endpoint based on strategy"""
        if len(endpoints) == 1:
            return endpoints[0]
        
        if self.strategy == LoadBalancingStrategy.ROUND_ROBIN:
            return self._round_robin_select(endpoints, request.model)
        elif self.strategy == LoadBalancingStrategy.LEAST_CONNECTIONS:
            return self._least_connections_select(endpoints)
        elif self.strategy == LoadBalancingStrategy.RESPONSE_TIME:
            return self._response_time_select(endpoints)
        elif self.strategy == LoadBalancingStrategy.RANDOM:
            return self._random_select(endpoints)
        else:
            return endpoints[0]  # Default to first endpoint
    
    def _round_robin_select(self, endpoints: List[ModelEndpoint], model_name: str) -> ModelEndpoint:
        """Round-robin endpoint selection"""
        if model_name not in self.round_robin_counters:
            self.round_robin_counters[model_name] = 0
        
        selected_index = self.round_robin_counters[model_name] % len(endpoints)
        self.round_robin_counters[model_name] += 1
        
        return endpoints[selected_index]
    
    def _least_connections_select(self, endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        """Select endpoint with least active connections"""
        return min(endpoints, key=lambda x: x.current_connections)
    
    def _response_time_select(self, endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        """Select endpoint with best average response time"""
        # Weight by both response time and current load
        def score(endpoint):
            load_factor = endpoint.current_connections / endpoint.capacity
            return endpoint.avg_response_time * (1 + load_factor)
        
        return min(endpoints, key=score)
    
    def _random_select(self, endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        """Random endpoint selection with priority weighting"""
        # Weight selection by priority
        weights = [endpoint.priority for endpoint in endpoints]
        total_weight = sum(weights)
        
        r = random.uniform(0, total_weight)
        cumulative = 0
        
        for i, weight in enumerate(weights):
            cumulative += weight
            if r <= cumulative:
                return endpoints[i]
        
        return endpoints[-1]  # Fallback
    
    def _health_check_endpoint(self, endpoint: ModelEndpoint):
        """Perform health check on endpoint (simulated)"""
        # In a real implementation, this would make an HTTP request
        # to the endpoint's health check URL
        
        endpoint.last_health_check = time.time()
        
        # Simulate health check with 95% success rate
        if random.random() < 0.95:
            endpoint.status = "healthy"
            if endpoint.error_count > 0:
                endpoint.error_count = max(0, endpoint.error_count - 1)
        else:
            endpoint.error_count += 1
            if endpoint.error_count >= 5:
                endpoint.status = "unhealthy"
                logger.warning(f"Endpoint {endpoint.endpoint_id} marked unhealthy")
    
    def update_endpoint_metrics(
        self,
        endpoint_id: str,
        response_time: float,
        success: bool,
        connections_delta: int = 0
    ):
        """Update endpoint metrics after request completion"""
        endpoint = self.find_endpoint_by_id(endpoint_id)
        if not endpoint:
            return
        
        # Update response time (moving average)
        if endpoint.total_requests > 0:
            alpha = 0.1  # Smoothing factor
            endpoint.avg_response_time = (
                alpha * response_time + 
                (1 - alpha) * endpoint.avg_response_time
            )
        else:
            endpoint.avg_response_time = response_time
        
        # Update request count
        endpoint.total_requests += 1
        
        # Update connection count
        endpoint.current_connections = max(0, endpoint.current_connections + connections_delta)
        
        # Update error count
        if not success:
            endpoint.error_count += 1
        elif endpoint.error_count > 0:
            endpoint.error_count = max(0, endpoint.error_count - 1)
    
    def find_endpoint_by_id(self, endpoint_id: str) -> Optional[ModelEndpoint]:
        """Find endpoint by ID across all models"""
        for model_endpoints in self.endpoints.values():
            for endpoint in model_endpoints:
                if endpoint.endpoint_id == endpoint_id:
                    return endpoint
        return None
    
    def add_endpoint(self, model_name: str, endpoint: ModelEndpoint):
        """Add new endpoint for a model"""
        if model_name not in self.endpoints:
            self.endpoints[model_name] = []
        
        self.endpoints[model_name].append(endpoint)
        logger.info(f"Added endpoint {endpoint.endpoint_id} for model {model_name}")
    
    def remove_endpoint(self, endpoint_id: str) -> bool:
        """Remove endpoint by ID"""
        for model_name, model_endpoints in self.endpoints.items():
            for i, endpoint in enumerate(model_endpoints):
                if endpoint.endpoint_id == endpoint_id:
                    del model_endpoints[i]
                    logger.info(f"Removed endpoint {endpoint_id} from model {model_name}")
                    return True
        return False
    
    def set_strategy(self, strategy: LoadBalancingStrategy):
        """Change load balancing strategy"""
        self.strategy = strategy
        logger.info(f"Load balancing strategy changed to {strategy.value}")
    
    def get_endpoint_stats(self) -> Dict[str, Any]:
        """Get routing statistics"""
        stats = {
            "strategy": self.strategy.value,
            "models": {},
            "total_endpoints": 0,
            "healthy_endpoints": 0
        }
        
        for model_name, model_endpoints in self.endpoints.items():
            model_stats = {
                "total_endpoints": len(model_endpoints),
                "healthy_endpoints": 0,
                "endpoints": []
            }
            
            for endpoint in model_endpoints:
                endpoint_stats = {
                    "endpoint_id": endpoint.endpoint_id,
                    "status": endpoint.status,
                    "current_connections": endpoint.current_connections,
                    "avg_response_time": endpoint.avg_response_time,
                    "total_requests": endpoint.total_requests,
                    "error_count": endpoint.error_count,
                    "capacity_utilization": endpoint.current_connections / endpoint.capacity * 100
                }
                
                model_stats["endpoints"].append(endpoint_stats)
                
                if endpoint.status == "healthy":
                    model_stats["healthy_endpoints"] += 1
                    stats["healthy_endpoints"] += 1
                
                stats["total_endpoints"] += 1
            
            stats["models"][model_name] = model_stats
        
        return stats
    
    def get_optimal_model_for_request(self, request: InferenceRequest) -> str:
        """
        Suggest optimal model based on request characteristics
        Considers factors like token length, complexity, cost, latency requirements
        """
        message_length = sum(len(msg.content) for msg in request.messages)
        max_tokens = request.max_tokens or 1024
        
        # Simple heuristics for model selection
        if message_length > 10000 or max_tokens > 2048:
            # Long contexts - prefer Claude or GPT-4
            if "claude-3-opus" in self.endpoints:
                return "claude-3-opus"
            elif "gpt-4" in self.endpoints:
                return "gpt-4"
        
        if request.temperature > 1.0:
            # High creativity - prefer GPT-4
            if "gpt-4" in self.endpoints:
                return "gpt-4"
        
        # For simple requests, prefer faster/cheaper models
        if message_length < 1000 and max_tokens < 512:
            if "llama-2-70b" in self.endpoints:
                return "llama-2-70b"  # Local GPU, faster response
            elif "gpt-3.5-turbo" in self.endpoints:
                return "gpt-3.5-turbo"
        
        # Default to original model
        return request.model
