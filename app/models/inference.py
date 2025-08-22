"""
LLM Inference Engine for Deploy.ai
Handles inference requests across different model providers with GPU optimization
"""

import asyncio
import time
import logging
import json
from typing import List, Dict, Any, Optional, AsyncGenerator
from abc import ABC, abstractmethod

import httpx
from pydantic import BaseModel

from app.models.schemas import Message, InferenceResult
from app.utils.cache import get_redis_client

logger = logging.getLogger(__name__)

class ModelProvider(ABC):
    """Abstract base class for model providers"""
    
    @abstractmethod
    async def infer(self, messages: List[Message], **kwargs) -> InferenceResult:
        pass
    
    @abstractmethod
    async def stream_infer(self, messages: List[Message], **kwargs) -> AsyncGenerator[str, None]:
        pass

class OpenAIProvider(ModelProvider):
    """OpenAI API provider for GPT models"""
    
    def __init__(self, api_key: str = None):
        import os
        self.api_key = api_key or os.getenv("OPENAI_API_KEY", "sk-dummy-key")
        print(f"DEBUG: OpenAI API key starts with: {self.api_key[:20] if self.api_key else 'None'}...")
        self.base_url = "https://api.openai.com/v1"
        self.client = httpx.AsyncClient(timeout=120.0)
    
    async def infer(self, messages: List[Message], **kwargs) -> InferenceResult:
        """Synchronous inference via OpenAI API"""
        start_time = time.time()
        
        payload = {
            "model": kwargs.get("model", "gpt-4"),
            "messages": [{"role": msg.role, "content": msg.content} for msg in messages],
            "max_tokens": kwargs.get("max_tokens", 1024),
            "temperature": kwargs.get("temperature", 0.7),
            "top_p": kwargs.get("top_p", 1.0),
            "stream": False
        }
        
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        try:
            response = await self.client.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers
            )
            response.raise_for_status()
            
            result = response.json()
            content = result["choices"][0]["message"]["content"]
            tokens_used = result["usage"]["total_tokens"]
            
            return InferenceResult(
                response=content,
                tokens_used=tokens_used,
                model_used=payload["model"],
                processing_time=time.time() - start_time
            )
            
        except Exception as e:
            logger.error(f"OpenAI inference error: {e}")
            raise Exception(f"OpenAI API error: {str(e)}")
    
    async def stream_infer(self, messages: List[Message], **kwargs) -> AsyncGenerator[str, None]:
        """Streaming inference via OpenAI API"""
        payload = {
            "model": kwargs.get("model", "gpt-4"),
            "messages": [{"role": msg.role, "content": msg.content} for msg in messages],
            "max_tokens": kwargs.get("max_tokens", 1024),
            "temperature": kwargs.get("temperature", 0.7),
            "top_p": kwargs.get("top_p", 1.0),
            "stream": True
        }
        
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        try:
            async with self.client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers
            ) as response:
                response.raise_for_status()
                
                async for line in response.aiter_lines():
                    if line.startswith("data: "):
                        data = line[6:]  # Remove "data: " prefix
                        
                        if data == "[DONE]":
                            break
                        
                        try:
                            chunk = json.loads(data)
                            if "choices" in chunk and chunk["choices"]:
                                delta = chunk["choices"][0].get("delta", {})
                                if "content" in delta:
                                    yield delta["content"]
                        except json.JSONDecodeError:
                            continue
                            
        except Exception as e:
            logger.error(f"OpenAI streaming error: {e}")
            yield f"Error: {str(e)}"

class AnthropicProvider(ModelProvider):
    """Anthropic API provider for Claude models"""
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or "sk-ant-dummy-key"  # Replace with real key
        self.base_url = "https://api.anthropic.com/v1"
        self.client = httpx.AsyncClient(timeout=120.0)
    
    async def infer(self, messages: List[Message], **kwargs) -> InferenceResult:
        """Synchronous inference via Anthropic API"""
        start_time = time.time()
        
        # Convert messages to Anthropic format
        system_msg = ""
        conversation = []
        
        for msg in messages:
            if msg.role == "system":
                system_msg = msg.content
            else:
                conversation.append({"role": msg.role, "content": msg.content})
        
        payload = {
            "model": kwargs.get("model", "claude-3-opus-20240229"),
            "max_tokens": kwargs.get("max_tokens", 1024),
            "temperature": kwargs.get("temperature", 0.7),
            "messages": conversation
        }
        
        if system_msg:
            payload["system"] = system_msg
        
        headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01"
        }
        
        try:
            response = await self.client.post(
                f"{self.base_url}/messages",
                json=payload,
                headers=headers
            )
            response.raise_for_status()
            
            result = response.json()
            content = result["content"][0]["text"]
            tokens_used = result["usage"]["input_tokens"] + result["usage"]["output_tokens"]
            
            return InferenceResult(
                response=content,
                tokens_used=tokens_used,
                model_used=payload["model"],
                processing_time=time.time() - start_time
            )
            
        except Exception as e:
            logger.error(f"Anthropic inference error: {e}")
            raise Exception(f"Anthropic API error: {str(e)}")
    
    async def stream_infer(self, messages: List[Message], **kwargs) -> AsyncGenerator[str, None]:
        """Streaming inference via Anthropic API"""
        # Implementation would be similar to OpenAI but with Anthropic's streaming format
        # For now, simulate streaming by chunking the response
        result = await self.infer(messages, **kwargs)
        words = result.response.split()
        
        for word in words:
            yield word + " "
            await asyncio.sleep(0.05)  # Simulate streaming delay

class LocalGPUProvider(ModelProvider):
    """Local GPU provider using Transformers library"""
    
    def __init__(self):
        self.models = {}
        self.device = None
        self._initialize_gpu()
    
    def _initialize_gpu(self):
        """Initialize GPU support if available"""
        try:
            import torch
            if torch.cuda.is_available():
                self.device = "cuda"
                logger.info(f"GPU initialized: {torch.cuda.get_device_name()}")
            else:
                self.device = "cpu"
                logger.info("GPU not available, using CPU")
        except ImportError:
            logger.warning("PyTorch not available, GPU support disabled")
            self.device = "cpu"
    
    async def load_model(self, model_name: str):
        """Load model into GPU memory"""
        if model_name in self.models:
            return
        
        try:
            from transformers import AutoTokenizer, AutoModelForCausalLM
            import torch
            
            logger.info(f"Loading model {model_name}...")
            
            tokenizer = AutoTokenizer.from_pretrained(model_name)
            model = AutoModelForCausalLM.from_pretrained(
                model_name,
                torch_dtype=torch.float16 if self.device == "cuda" else torch.float32,
                device_map="auto" if self.device == "cuda" else None
            )
            
            self.models[model_name] = {
                "tokenizer": tokenizer,
                "model": model
            }
            
            logger.info(f"Model {model_name} loaded successfully")
            
        except Exception as e:
            logger.error(f"Error loading model {model_name}: {e}")
            raise
    
    async def infer(self, messages: List[Message], **kwargs) -> InferenceResult:
        """Local GPU inference"""
        start_time = time.time()
        model_name = kwargs.get("model", "microsoft/DialoGPT-medium")
        
        await self.load_model(model_name)
        
        try:
            import torch
            
            model_dict = self.models[model_name]
            tokenizer = model_dict["tokenizer"]
            model = model_dict["model"]
            
            # Format conversation
            conversation = ""
            for msg in messages:
                conversation += f"{msg.role}: {msg.content}\n"
            conversation += "assistant:"
            
            # Tokenize and generate
            inputs = tokenizer.encode(conversation, return_tensors="pt")
            if self.device == "cuda":
                inputs = inputs.to("cuda")
            
            max_tokens = kwargs.get("max_tokens", 1024)
            temperature = kwargs.get("temperature", 0.7)
            
            with torch.no_grad():
                outputs = model.generate(
                    inputs,
                    max_new_tokens=max_tokens,
                    temperature=temperature,
                    do_sample=True,
                    pad_token_id=tokenizer.eos_token_id
                )
            
            # Decode response
            response = tokenizer.decode(outputs[0][inputs.shape[1]:], skip_special_tokens=True)
            tokens_used = outputs.shape[1] - inputs.shape[1]
            
            return InferenceResult(
                response=response.strip(),
                tokens_used=tokens_used,
                model_used=model_name,
                processing_time=time.time() - start_time
            )
            
        except Exception as e:
            logger.error(f"Local GPU inference error: {e}")
            raise Exception(f"Local inference error: {str(e)}")
    
    async def stream_infer(self, messages: List[Message], **kwargs) -> AsyncGenerator[str, None]:
        """Streaming local inference"""
        # For simplicity, simulate streaming by chunking the response
        result = await self.infer(messages, **kwargs)
        words = result.response.split()
        
        for word in words:
            yield word + " "
            await asyncio.sleep(0.1)  # Simulate processing time

class LLMInferenceEngine:
    """Main inference engine that routes to appropriate providers"""
    
    def __init__(self):
        self.providers = {
            "openai": OpenAIProvider(),
            "anthropic": AnthropicProvider(),
            "local": LocalGPUProvider()
        }
        
        # Model to provider mapping
        self.model_mapping = {
            "gpt-4": "openai",
            "gpt-4-turbo": "openai",
            "gpt-4-vision": "openai",
            "gpt-3.5-turbo": "openai",
            "claude-3-opus": "anthropic",
            "claude-3-sonnet": "anthropic",
            "claude-3-haiku": "anthropic",
            "llama-2-70b": "local",
            "mixtral-8x7b": "local"
        }
    
    def get_provider(self, model: str) -> ModelProvider:
        """Get the appropriate provider for a model"""
        provider_name = self.model_mapping.get(model, "openai")
        return self.providers[provider_name]
    
    async def infer(self, model: str, messages: List[Message], **kwargs) -> InferenceResult:
        """Perform inference with the specified model"""
        provider = self.get_provider(model)
        
        try:
            result = await provider.infer(messages, model=model, **kwargs)
            
            # Log performance metrics
            logger.info(
                f"Inference completed - Model: {model}, "
                f"Tokens: {result.tokens_used}, "
                f"Time: {result.processing_time:.2f}s"
            )
            
            return result
            
        except Exception as e:
            logger.error(f"Inference failed for model {model}: {e}")
            raise
    
    async def stream_infer(self, model: str, messages: List[Message], **kwargs) -> AsyncGenerator[str, None]:
        """Perform streaming inference"""
        provider = self.get_provider(model)
        
        try:
            async for chunk in provider.stream_infer(messages, model=model, **kwargs):
                yield chunk
                
        except Exception as e:
            logger.error(f"Streaming inference failed for model {model}: {e}")
            yield f"Error: {str(e)}"

async def warm_up_gpu():
    """Warm up GPU with a simple inference to reduce cold start latency"""
    try:
        import torch
        if torch.cuda.is_available():
            # Create a small tensor operation to initialize CUDA
            dummy = torch.randn(100, 100).cuda()
            result = torch.matmul(dummy, dummy)
            logger.info("GPU warmed up successfully")
    except Exception as e:
        logger.warning(f"GPU warmup failed: {e}")

def get_gpu_metrics() -> Dict[str, Any]:
    """Get current GPU utilization metrics"""
    try:
        import torch
        if torch.cuda.is_available():
            gpu_id = 0
            utilization = torch.cuda.utilization(gpu_id)
            memory_used = torch.cuda.memory_allocated(gpu_id) / 1024**2  # MB
            memory_total = torch.cuda.get_device_properties(gpu_id).total_memory / 1024**2  # MB
            
            return {
                "gpu_utilization": utilization,
                "memory_used_mb": memory_used,
                "memory_total_mb": memory_total,
                "memory_percent": (memory_used / memory_total) * 100
            }
    except Exception as e:
        logger.warning(f"Could not get GPU metrics: {e}")
    
    return {
        "gpu_utilization": None,
        "memory_used_mb": 0,
        "memory_total_mb": 0,
        "memory_percent": 0
    }
