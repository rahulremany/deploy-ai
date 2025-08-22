"""
WebSocket endpoints for Deploy.ai streaming inference and real-time monitoring
Handles real-time communication for streaming LLM responses and metrics
"""

import asyncio
import json
import time
from typing import Dict, Set
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from fastapi.websockets import WebSocketState
import logging

from app.models.schemas import StreamingRequest, Message
from app.models.inference import LLMInferenceEngine
from app.monitoring.dashboard import MetricsCollector

router = APIRouter()
logger = logging.getLogger(__name__)

# Connection management
class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        self.inference_connections: Set[str] = set()
        self.monitoring_connections: Set[str] = set()
    
    async def connect(self, websocket: WebSocket, connection_id: str, connection_type: str = "inference"):
        await websocket.accept()
        self.active_connections[connection_id] = websocket
        
        if connection_type == "inference":
            self.inference_connections.add(connection_id)
        elif connection_type == "monitoring":
            self.monitoring_connections.add(connection_id)
        
        logger.info(f"Client {connection_id} connected for {connection_type}")
    
    def disconnect(self, connection_id: str):
        if connection_id in self.active_connections:
            del self.active_connections[connection_id]
        
        self.inference_connections.discard(connection_id)
        self.monitoring_connections.discard(connection_id)
        
        logger.info(f"Client {connection_id} disconnected")
    
    async def send_personal_message(self, message: dict, connection_id: str):
        if connection_id in self.active_connections:
            websocket = self.active_connections[connection_id]
            if websocket.client_state == WebSocketState.CONNECTED:
                await websocket.send_json(message)
    
    async def broadcast_to_monitoring(self, message: dict):
        """Broadcast metrics to all monitoring connections"""
        disconnected = []
        
        for connection_id in self.monitoring_connections:
            websocket = self.active_connections.get(connection_id)
            if websocket and websocket.client_state == WebSocketState.CONNECTED:
                try:
                    await websocket.send_json(message)
                except Exception as e:
                    logger.error(f"Error broadcasting to {connection_id}: {e}")
                    disconnected.append(connection_id)
            else:
                disconnected.append(connection_id)
        
        # Clean up disconnected clients
        for conn_id in disconnected:
            self.disconnect(conn_id)

manager = ConnectionManager()
llm_engine = LLMInferenceEngine()
metrics_collector = MetricsCollector()

@router.websocket("/inference")
async def websocket_inference(
    websocket: WebSocket,
    api_key: str = Query(..., description="API key for authentication")
):
    """
    WebSocket endpoint for streaming LLM inference
    Provides real-time token-by-token responses
    """
    connection_id = str(uuid4())
    
    # Basic API key validation
    if api_key not in ["sk-deploy-ai-dev", "sk-deploy-ai-prod"]:
        await websocket.close(code=4001, reason="Invalid API key")
        return
    
    await manager.connect(websocket, connection_id, "inference")
    
    try:
        # Send welcome message
        await manager.send_personal_message({
            "type": "connection",
            "status": "connected",
            "connection_id": connection_id,
            "message": "Welcome to Deploy.ai streaming inference"
        }, connection_id)
        
        while True:
            # Receive inference request
            data = await websocket.receive_json()
            
            if data.get("type") == "inference_request":
                await handle_streaming_inference(connection_id, data)
            elif data.get("type") == "ping":
                await manager.send_personal_message({
                    "type": "pong",
                    "timestamp": time.time()
                }, connection_id)
            else:
                await manager.send_personal_message({
                    "type": "error",
                    "message": "Unknown message type"
                }, connection_id)
                
    except WebSocketDisconnect:
        manager.disconnect(connection_id)
    except Exception as e:
        logger.error(f"WebSocket error for {connection_id}: {e}")
        await manager.send_personal_message({
            "type": "error",
            "message": str(e)
        }, connection_id)
        manager.disconnect(connection_id)

async def handle_streaming_inference(connection_id: str, data: dict):
    """Handle streaming inference request"""
    try:
        # Parse request
        request = StreamingRequest(**data["request"])
        request_id = str(uuid4())
        start_time = time.time()
        
        # Send acknowledgment
        await manager.send_personal_message({
            "type": "inference_start",
            "request_id": request_id,
            "model": request.model,
            "timestamp": start_time
        }, connection_id)
        
        # Convert messages to proper format
        messages = [Message(**msg) for msg in request.messages]
        
        # Stream inference results
        token_count = 0
        full_response = ""
        
        async for chunk in llm_engine.stream_infer(
            model=request.model,
            messages=messages,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            top_p=request.top_p
        ):
            token_count += 1
            full_response += chunk
            
            # Send token chunk
            await manager.send_personal_message({
                "type": "token",
                "request_id": request_id,
                "content": chunk,
                "token_index": token_count
            }, connection_id)
            
            # Small delay to prevent overwhelming the client
            await asyncio.sleep(0.01)
        
        # Send completion message
        processing_time = time.time() - start_time
        await manager.send_personal_message({
            "type": "inference_complete",
            "request_id": request_id,
            "full_response": full_response,
            "tokens_generated": token_count,
            "processing_time": processing_time
        }, connection_id)
        
        # Record metrics
        metrics_collector.record_streaming_request(
            model=request.model,
            tokens=token_count,
            duration=processing_time
        )
        
    except Exception as e:
        logger.error(f"Streaming inference error: {e}")
        await manager.send_personal_message({
            "type": "inference_error",
            "request_id": data.get("request_id", "unknown"),
            "error": str(e)
        }, connection_id)

@router.websocket("/monitoring")
async def websocket_monitoring(
    websocket: WebSocket,
    api_key: str = Query(..., description="API key for authentication")
):
    """
    WebSocket endpoint for real-time monitoring dashboard
    Streams metrics and system status updates
    """
    connection_id = str(uuid4())
    
    # Basic API key validation
    if api_key not in ["sk-deploy-ai-dev", "sk-deploy-ai-prod"]:
        await websocket.close(code=4001, reason="Invalid API key")
        return
    
    await manager.connect(websocket, connection_id, "monitoring")
    
    try:
        # Send initial metrics
        await manager.send_personal_message({
            "type": "metrics_update",
            "data": metrics_collector.get_current_metrics(),
            "timestamp": time.time()
        }, connection_id)
        
        while True:
            try:
                # Wait for client messages (mainly keep-alive)
                data = await asyncio.wait_for(websocket.receive_json(), timeout=30.0)
                
                if data.get("type") == "ping":
                    await manager.send_personal_message({
                        "type": "pong",
                        "timestamp": time.time()
                    }, connection_id)
                    
            except asyncio.TimeoutError:
                # Send periodic metrics update
                await manager.send_personal_message({
                    "type": "metrics_update",
                    "data": metrics_collector.get_current_metrics(),
                    "timestamp": time.time()
                }, connection_id)
                
    except WebSocketDisconnect:
        manager.disconnect(connection_id)
    except Exception as e:
        logger.error(f"Monitoring WebSocket error for {connection_id}: {e}")
        manager.disconnect(connection_id)

# Background task to broadcast metrics
async def broadcast_metrics():
    """Background task to broadcast metrics to monitoring clients"""
    while True:
        try:
            if manager.monitoring_connections:
                metrics_data = {
                    "type": "metrics_broadcast",
                    "data": metrics_collector.get_current_metrics(),
                    "timestamp": time.time(),
                    "active_connections": len(manager.active_connections)
                }
                
                await manager.broadcast_to_monitoring(metrics_data)
            
            await asyncio.sleep(10)  # Broadcast every 10 seconds
            
        except Exception as e:
            logger.error(f"Error in metrics broadcast: {e}")
            await asyncio.sleep(5)

# Start background task (would be handled by the main app)
def start_metrics_broadcaster():
    """Start the metrics broadcasting task"""
    asyncio.create_task(broadcast_metrics())

@router.websocket("/system")
async def websocket_system_events(
    websocket: WebSocket,
    api_key: str = Query(..., description="API key for authentication")
):
    """
    WebSocket endpoint for system events and alerts
    Streams deployment status, scaling events, errors, etc.
    """
    connection_id = str(uuid4())
    
    if api_key not in ["sk-deploy-ai-dev", "sk-deploy-ai-prod"]:
        await websocket.close(code=4001, reason="Invalid API key")
        return
    
    await manager.connect(websocket, connection_id, "system")
    
    try:
        await manager.send_personal_message({
            "type": "system_connected",
            "connection_id": connection_id,
            "message": "Connected to system events stream"
        }, connection_id)
        
        while True:
            # In a real implementation, this would listen to:
            # - Kubernetes events
            # - Terraform deployment status
            # - System alerts and notifications
            # - Auto-scaling events
            
            await asyncio.sleep(30)
            
            # Send periodic system status
            await manager.send_personal_message({
                "type": "system_status",
                "status": "healthy",
                "deployments": 3,
                "active_replicas": 8,
                "pending_scaling": 0,
                "timestamp": time.time()
            }, connection_id)
                
    except WebSocketDisconnect:
        manager.disconnect(connection_id)
    except Exception as e:
        logger.error(f"System events WebSocket error for {connection_id}: {e}")
        manager.disconnect(connection_id)
