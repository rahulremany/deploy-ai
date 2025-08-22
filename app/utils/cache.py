"""
Redis caching utilities for Deploy.ai
Handles caching of inference results and application state
"""

import json
import hashlib
import time
import logging
from typing import Optional, Dict, Any, Union
import os

import redis.asyncio as aioredis
from redis.asyncio import Redis

from app.models.schemas import InferenceRequest, CacheEntry

logger = logging.getLogger(__name__)

# Redis configuration
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
REDIS_DB = int(os.getenv("REDIS_DB", "0"))
CACHE_PREFIX = "deploy_ai"

class RedisCache:
    """Redis cache client with async support"""
    
    def __init__(self, redis_url: str = REDIS_URL):
        self.redis_url = redis_url
        self._client: Optional[Redis] = None
    
    async def get_client(self) -> Redis:
        """Get or create Redis client"""
        if self._client is None:
            self._client = aioredis.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=5,
                socket_keepalive=True,
                socket_keepalive_options={},
                health_check_interval=30
            )
        return self._client
    
    async def ping(self) -> bool:
        """Test Redis connection"""
        try:
            client = await self.get_client()
            await client.ping()
            return True
        except Exception as e:
            logger.error(f"Redis ping failed: {e}")
            return False
    
    async def close(self):
        """Close Redis connection"""
        if self._client:
            await self._client.close()
            self._client = None

# Global cache instance
_cache_instance: Optional[RedisCache] = None

def get_redis_client() -> Redis:
    """Get Redis client for synchronous operations"""
    global _cache_instance
    if _cache_instance is None:
        _cache_instance = RedisCache()
    
    # For sync operations, we'll need to use the sync client
    import redis
    return redis.from_url(REDIS_URL, decode_responses=True)

async def get_async_redis_client() -> Redis:
    """Get async Redis client"""
    global _cache_instance
    if _cache_instance is None:
        _cache_instance = RedisCache()
    return await _cache_instance.get_client()

def cache_key_for_request(request: InferenceRequest) -> str:
    """Generate cache key for inference request"""
    # Create deterministic hash of request parameters
    cache_data = {
        "model": request.model,
        "messages": [{"role": msg.role, "content": msg.content} for msg in request.messages],
        "max_tokens": request.max_tokens,
        "temperature": request.temperature,
        "top_p": request.top_p
    }
    
    # Sort to ensure consistent ordering
    cache_string = json.dumps(cache_data, sort_keys=True)
    cache_hash = hashlib.sha256(cache_string.encode()).hexdigest()[:16]
    
    return f"{CACHE_PREFIX}:inference:{cache_hash}"

def deployment_cache_key(deployment_id: str) -> str:
    """Generate cache key for deployment info"""
    return f"{CACHE_PREFIX}:deployment:{deployment_id}"

def metrics_cache_key() -> str:
    """Generate cache key for metrics"""
    return f"{CACHE_PREFIX}:metrics:current"

class CacheManager:
    """High-level cache management utilities"""
    
    def __init__(self):
        self.redis_client = get_redis_client()
    
    async def cache_inference_result(
        self, 
        request: InferenceRequest, 
        response: str, 
        tokens_used: int,
        model_used: str,
        ttl: int = 3600
    ) -> bool:
        """Cache inference result"""
        try:
            cache_key = cache_key_for_request(request)
            
            cache_entry = CacheEntry(
                response=response,
                tokens_used=tokens_used,
                model=model_used,
                timestamp=time.time(),
                ttl=ttl
            )
            
            # Store with expiration
            await self.redis_client.setex(
                cache_key,
                ttl,
                cache_entry.json()
            )
            
            logger.debug(f"Cached inference result with key: {cache_key}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to cache inference result: {e}")
            return False
    
    async def get_cached_inference(self, request: InferenceRequest) -> Optional[CacheEntry]:
        """Retrieve cached inference result"""
        try:
            cache_key = cache_key_for_request(request)
            cached_data = await self.redis_client.get(cache_key)
            
            if cached_data:
                cache_entry = CacheEntry.parse_raw(cached_data)
                logger.debug(f"Cache hit for key: {cache_key}")
                return cache_entry
            
            logger.debug(f"Cache miss for key: {cache_key}")
            return None
            
        except Exception as e:
            logger.error(f"Failed to retrieve cached inference: {e}")
            return None
    
    async def cache_deployment_info(
        self, 
        deployment_id: str, 
        deployment_data: Dict[str, Any],
        ttl: int = 86400  # 24 hours
    ) -> bool:
        """Cache deployment information"""
        try:
            cache_key = deployment_cache_key(deployment_id)
            
            await self.redis_client.setex(
                cache_key,
                ttl,
                json.dumps(deployment_data)
            )
            
            logger.debug(f"Cached deployment info: {deployment_id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to cache deployment info: {e}")
            return False
    
    async def get_deployment_info(self, deployment_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve cached deployment information"""
        try:
            cache_key = deployment_cache_key(deployment_id)
            cached_data = await self.redis_client.get(cache_key)
            
            if cached_data:
                return json.loads(cached_data)
            
            return None
            
        except Exception as e:
            logger.error(f"Failed to retrieve deployment info: {e}")
            return None
    
    async def cache_metrics(self, metrics_data: Dict[str, Any], ttl: int = 60) -> bool:
        """Cache current metrics"""
        try:
            cache_key = metrics_cache_key()
            
            await self.redis_client.setex(
                cache_key,
                ttl,
                json.dumps(metrics_data)
            )
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to cache metrics: {e}")
            return False
    
    async def get_cached_metrics(self) -> Optional[Dict[str, Any]]:
        """Retrieve cached metrics"""
        try:
            cache_key = metrics_cache_key()
            cached_data = await self.redis_client.get(cache_key)
            
            if cached_data:
                return json.loads(cached_data)
            
            return None
            
        except Exception as e:
            logger.error(f"Failed to retrieve cached metrics: {e}")
            return None
    
    async def invalidate_pattern(self, pattern: str) -> int:
        """Invalidate cache entries matching pattern"""
        try:
            keys = await self.redis_client.keys(f"{CACHE_PREFIX}:{pattern}")
            if keys:
                deleted = await self.redis_client.delete(*keys)
                logger.info(f"Invalidated {deleted} cache entries matching {pattern}")
                return deleted
            return 0
            
        except Exception as e:
            logger.error(f"Failed to invalidate cache pattern {pattern}: {e}")
            return 0
    
    async def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics"""
        try:
            info = await self.redis_client.info()
            
            # Get key counts by prefix
            inference_keys = len(await self.redis_client.keys(f"{CACHE_PREFIX}:inference:*"))
            deployment_keys = len(await self.redis_client.keys(f"{CACHE_PREFIX}:deployment:*"))
            metrics_keys = len(await self.redis_client.keys(f"{CACHE_PREFIX}:metrics:*"))
            
            return {
                "memory_usage_mb": info.get("used_memory", 0) / (1024 * 1024),
                "total_keys": info.get("db0", {}).get("keys", 0) if "db0" in info else 0,
                "hit_rate": info.get("keyspace_hits", 0) / max(1, info.get("keyspace_hits", 0) + info.get("keyspace_misses", 0)),
                "inference_cache_keys": inference_keys,
                "deployment_cache_keys": deployment_keys,
                "metrics_cache_keys": metrics_keys,
                "uptime_seconds": info.get("uptime_in_seconds", 0)
            }
            
        except Exception as e:
            logger.error(f"Failed to get cache stats: {e}")
            return {}

# Rate limiting utilities
class RateLimiter:
    """Redis-based rate limiter"""
    
    def __init__(self, redis_client: Redis):
        self.redis_client = redis_client
    
    async def is_allowed(
        self, 
        key: str, 
        limit: int, 
        window: int,
        identifier: str = "default"
    ) -> bool:
        """
        Check if request is allowed under rate limit
        Uses sliding window algorithm
        """
        try:
            rate_key = f"{CACHE_PREFIX}:rate_limit:{identifier}:{key}"
            current_time = int(time.time())
            
            # Remove expired entries
            await self.redis_client.zremrangebyscore(
                rate_key, 
                0, 
                current_time - window
            )
            
            # Count current requests
            current_count = await self.redis_client.zcard(rate_key)
            
            if current_count >= limit:
                return False
            
            # Add current request
            await self.redis_client.zadd(
                rate_key, 
                {str(current_time): current_time}
            )
            
            # Set expiration
            await self.redis_client.expire(rate_key, window)
            
            return True
            
        except Exception as e:
            logger.error(f"Rate limiting error: {e}")
            # Fail open - allow request if rate limiter fails
            return True

# Global cache manager instance
cache_manager = CacheManager()

# Convenience functions
async def cache_inference(request: InferenceRequest, response: str, tokens: int, model: str) -> bool:
    """Convenience function to cache inference result"""
    return await cache_manager.cache_inference_result(request, response, tokens, model)

async def get_cached_result(request: InferenceRequest) -> Optional[CacheEntry]:
    """Convenience function to get cached result"""
    return await cache_manager.get_cached_inference(request)

async def clear_cache_pattern(pattern: str) -> int:
    """Convenience function to clear cache pattern"""
    return await cache_manager.invalidate_pattern(pattern)
