"""
Real-time monitoring dashboard for Deploy.ai
WebSocket-based metrics collection and visualization
"""

import asyncio
import json
import time
import logging
import threading
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
import statistics

import psutil
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.models.inference import get_gpu_metrics
from app.utils.cache import get_redis_client

logger = logging.getLogger(__name__)

@dataclass
class SystemMetrics:
    """System-level metrics"""
    timestamp: float
    cpu_percent: float
    memory_percent: float
    disk_percent: float
    network_sent_mb: float
    network_recv_mb: float
    active_processes: int

@dataclass
class InferenceMetrics:
    """Inference-specific metrics"""
    timestamp: float
    requests_per_second: float
    avg_response_time: float
    total_requests: int
    error_count: int
    cache_hit_rate: float
    active_connections: int

@dataclass
class DeploymentMetrics:
    """Deployment status metrics"""
    timestamp: float
    total_deployments: int
    running_deployments: int
    failed_deployments: int
    scaling_deployments: int
    total_replicas: int
    healthy_replicas: int

class MetricsCollector:
    """
    Collects and aggregates metrics from various sources
    Provides real-time data for the monitoring dashboard
    """
    
    def __init__(self):
        self.request_count = 0
        self.error_count = 0
        self.response_times: List[float] = []
        self.active_connections = 0
        self.last_reset = time.time()
        
        # Historical data (last 60 data points)
        self.system_metrics_history: List[SystemMetrics] = []
        self.inference_metrics_history: List[InferenceMetrics] = []
        self.deployment_metrics_history: List[DeploymentMetrics] = []
        
        # Network counters for delta calculation
        self.last_network_stats = psutil.net_io_counters()
        
        # Background collection thread
        self._collection_thread: Optional[threading.Thread] = None
        self._stop_collection = threading.Event()
        
        # Redis client for cache metrics
        self.redis_client = get_redis_client()
    
    def start(self):
        """Start metrics collection in background thread"""
        if self._collection_thread is None or not self._collection_thread.is_alive():
            self._stop_collection.clear()
            self._collection_thread = threading.Thread(target=self._collect_metrics_loop)
            self._collection_thread.daemon = True
            self._collection_thread.start()
            logger.info("Metrics collection started")
    
    def stop(self):
        """Stop metrics collection"""
        self._stop_collection.set()
        if self._collection_thread:
            self._collection_thread.join(timeout=5)
        logger.info("Metrics collection stopped")
    
    def _collect_metrics_loop(self):
        """Background metrics collection loop"""
        while not self._stop_collection.wait(30):  # Collect every 30 seconds
            try:
                self._collect_system_metrics()
                self._collect_inference_metrics()
                self._collect_deployment_metrics()
                self._cleanup_old_metrics()
            except Exception as e:
                logger.error(f"Error collecting metrics: {e}")
    
    def _collect_system_metrics(self):
        """Collect system-level metrics"""
        try:
            # CPU and memory
            cpu_percent = psutil.cpu_percent(interval=1)
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage('/')
            
            # Network delta
            current_network = psutil.net_io_counters()
            sent_delta = current_network.bytes_sent - self.last_network_stats.bytes_sent
            recv_delta = current_network.bytes_recv - self.last_network_stats.bytes_recv
            self.last_network_stats = current_network
            
            # Process count
            active_processes = len(psutil.pids())
            
            metrics = SystemMetrics(
                timestamp=time.time(),
                cpu_percent=cpu_percent,
                memory_percent=memory.percent,
                disk_percent=disk.percent,
                network_sent_mb=sent_delta / (1024 * 1024),
                network_recv_mb=recv_delta / (1024 * 1024),
                active_processes=active_processes
            )
            
            self.system_metrics_history.append(metrics)
            
        except Exception as e:
            logger.error(f"Error collecting system metrics: {e}")
    
    def _collect_inference_metrics(self):
        """Collect inference-specific metrics"""
        try:
            current_time = time.time()
            time_window = current_time - self.last_reset
            
            # Calculate rates
            requests_per_second = self.request_count / max(time_window, 1)
            error_rate = (self.error_count / max(self.request_count, 1)) * 100
            
            # Average response time
            avg_response_time = statistics.mean(self.response_times) if self.response_times else 0
            
            # Cache hit rate
            cache_hit_rate = self._calculate_cache_hit_rate()
            
            metrics = InferenceMetrics(
                timestamp=current_time,
                requests_per_second=requests_per_second,
                avg_response_time=avg_response_time,
                total_requests=self.request_count,
                error_count=self.error_count,
                cache_hit_rate=cache_hit_rate,
                active_connections=self.active_connections
            )
            
            self.inference_metrics_history.append(metrics)
            
        except Exception as e:
            logger.error(f"Error collecting inference metrics: {e}")
    
    def _collect_deployment_metrics(self):
        """Collect deployment status metrics"""
        try:
            # In a real implementation, this would query Kubernetes API
            # For now, simulate some deployment metrics
            
            metrics = DeploymentMetrics(
                timestamp=time.time(),
                total_deployments=5,
                running_deployments=4,
                failed_deployments=1,
                scaling_deployments=0,
                total_replicas=12,
                healthy_replicas=10
            )
            
            self.deployment_metrics_history.append(metrics)
            
        except Exception as e:
            logger.error(f"Error collecting deployment metrics: {e}")
    
    def _calculate_cache_hit_rate(self) -> float:
        """Calculate Redis cache hit rate"""
        try:
            info = self.redis_client.info()
            hits = info.get('keyspace_hits', 0)
            misses = info.get('keyspace_misses', 0)
            total = hits + misses
            
            return (hits / total * 100) if total > 0 else 0
            
        except Exception as e:
            logger.warning(f"Could not calculate cache hit rate: {e}")
            return 0
    
    def _cleanup_old_metrics(self):
        """Remove old metrics to prevent memory growth"""
        max_history = 60  # Keep last 60 data points (30 minutes at 30s intervals)
        
        if len(self.system_metrics_history) > max_history:
            self.system_metrics_history = self.system_metrics_history[-max_history:]
        
        if len(self.inference_metrics_history) > max_history:
            self.inference_metrics_history = self.inference_metrics_history[-max_history:]
        
        if len(self.deployment_metrics_history) > max_history:
            self.deployment_metrics_history = self.deployment_metrics_history[-max_history:]
        
        # Clear response times older than 5 minutes
        cutoff_time = time.time() - 300
        self.response_times = [rt for rt in self.response_times if rt > cutoff_time]
    
    def record_request(self, method: str, endpoint: str, status_code: int, duration: float):
        """Record a request for metrics tracking"""
        self.request_count += 1
        self.response_times.append(duration)
        
        if status_code >= 400:
            self.error_count += 1
        
        # Keep response times list manageable
        if len(self.response_times) > 1000:
            self.response_times = self.response_times[-500:]  # Keep last 500
    
    def record_streaming_request(self, model: str, tokens: int, duration: float):
        """Record streaming inference metrics"""
        self.record_request("POST", "/ws/inference", 200, duration)
    
    def increment_connections(self):
        """Increment active connection count"""
        self.active_connections += 1
    
    def decrement_connections(self):
        """Decrement active connection count"""
        self.active_connections = max(0, self.active_connections - 1)
    
    def get_current_metrics(self) -> Dict[str, Any]:
        """Get current metrics snapshot"""
        current_time = time.time()
        
        # Get latest metrics or create defaults
        latest_system = self.system_metrics_history[-1] if self.system_metrics_history else None
        latest_inference = self.inference_metrics_history[-1] if self.inference_metrics_history else None
        latest_deployment = self.deployment_metrics_history[-1] if self.deployment_metrics_history else None
        
        # GPU metrics
        gpu_metrics = get_gpu_metrics()
        
        return {
            "timestamp": current_time,
            "system": asdict(latest_system) if latest_system else {},
            "inference": asdict(latest_inference) if latest_inference else {},
            "deployment": asdict(latest_deployment) if latest_deployment else {},
            "gpu": gpu_metrics,
            "cache": {
                "hit_rate": self._calculate_cache_hit_rate(),
                "memory_usage": self._get_redis_memory_usage()
            }
        }
    
    def get_historical_metrics(self, hours: int = 1) -> Dict[str, List[Dict[str, Any]]]:
        """Get historical metrics for the specified time period"""
        cutoff_time = time.time() - (hours * 3600)
        
        filtered_system = [
            asdict(m) for m in self.system_metrics_history 
            if m.timestamp >= cutoff_time
        ]
        
        filtered_inference = [
            asdict(m) for m in self.inference_metrics_history 
            if m.timestamp >= cutoff_time
        ]
        
        filtered_deployment = [
            asdict(m) for m in self.deployment_metrics_history 
            if m.timestamp >= cutoff_time
        ]
        
        return {
            "system": filtered_system,
            "inference": filtered_inference,
            "deployment": filtered_deployment
        }
    
    def _get_redis_memory_usage(self) -> float:
        """Get Redis memory usage in MB"""
        try:
            info = self.redis_client.info()
            return info.get('used_memory', 0) / (1024 * 1024)
        except Exception:
            return 0
    
    @property
    def error_rate(self) -> float:
        """Calculate current error rate percentage"""
        if self.request_count == 0:
            return 0.0
        return (self.error_count / self.request_count) * 100
    
    @property
    def avg_response_time(self) -> float:
        """Calculate average response time"""
        if not self.response_times:
            return 0.0
        return statistics.mean(self.response_times[-100:])  # Last 100 requests
    
    @property
    def gpu_utilization(self) -> Optional[float]:
        """Get current GPU utilization"""
        gpu_metrics = get_gpu_metrics()
        return gpu_metrics.get("gpu_utilization")
    
    @property
    def memory_usage(self) -> Optional[float]:
        """Get current memory usage percentage"""
        latest_system = self.system_metrics_history[-1] if self.system_metrics_history else None
        return latest_system.memory_percent if latest_system else None

# HTML template for the dashboard
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Deploy.ai Monitoring Dashboard</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            margin: 0;
            padding: 20px;
            background-color: #f5f5f5;
        }
        .header {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 20px;
            border-radius: 8px;
            margin-bottom: 20px;
        }
        .metrics-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        .metric-card {
            background: white;
            border-radius: 8px;
            padding: 20px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }
        .metric-value {
            font-size: 2em;
            font-weight: bold;
            color: #333;
        }
        .metric-label {
            color: #666;
            font-size: 0.9em;
            margin-top: 5px;
        }
        .chart-container {
            background: white;
            border-radius: 8px;
            padding: 20px;
            margin-bottom: 20px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }
        .status-indicator {
            width: 12px;
            height: 12px;
            border-radius: 50%;
            display: inline-block;
            margin-right: 8px;
        }
        .status-healthy { background-color: #4CAF50; }
        .status-warning { background-color: #FF9800; }
        .status-error { background-color: #f44336; }
        .connection-status {
            position: fixed;
            top: 20px;
            right: 20px;
            padding: 10px;
            border-radius: 4px;
            color: white;
            font-weight: bold;
        }
        .connected { background-color: #4CAF50; }
        .disconnected { background-color: #f44336; }
    </style>
</head>
<body>
    <div id="connectionStatus" class="connection-status disconnected">Disconnected</div>
    
    <div class="header">
        <h1>Deploy.ai Monitoring Dashboard</h1>
        <p>Real-time LLM inference platform monitoring</p>
    </div>
    
    <div class="metrics-grid">
        <div class="metric-card">
            <div class="metric-value" id="requestsPerSecond">0</div>
            <div class="metric-label">Requests/Second</div>
        </div>
        <div class="metric-card">
            <div class="metric-value" id="avgResponseTime">0ms</div>
            <div class="metric-label">Avg Response Time</div>
        </div>
        <div class="metric-card">
            <div class="metric-value" id="errorRate">0%</div>
            <div class="metric-label">Error Rate</div>
        </div>
        <div class="metric-card">
            <div class="metric-value" id="activeConnections">0</div>
            <div class="metric-label">Active Connections</div>
        </div>
        <div class="metric-card">
            <div class="metric-value" id="gpuUtilization">N/A</div>
            <div class="metric-label">GPU Utilization</div>
        </div>
        <div class="metric-card">
            <div class="metric-value" id="cacheHitRate">0%</div>
            <div class="metric-label">Cache Hit Rate</div>
        </div>
    </div>
    
    <div class="chart-container">
        <h3>Response Time Trend</h3>
        <canvas id="responseTimeChart" width="400" height="200"></canvas>
    </div>
    
    <div class="chart-container">
        <h3>System Resources</h3>
        <canvas id="systemChart" width="400" height="200"></canvas>
    </div>
    
    <div class="chart-container">
        <h3>Deployment Status</h3>
        <canvas id="deploymentChart" width="400" height="200"></canvas>
    </div>

    <script>
        // WebSocket connection
        let ws;
        let charts = {};
        
        function connect() {
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const wsUrl = `${protocol}//${window.location.host}/ws/monitoring?api_key=sk-deploy-ai-dev`;
            
            ws = new WebSocket(wsUrl);
            
            ws.onopen = function() {
                document.getElementById('connectionStatus').textContent = 'Connected';
                document.getElementById('connectionStatus').className = 'connection-status connected';
            };
            
            ws.onmessage = function(event) {
                const data = JSON.parse(event.data);
                if (data.type === 'metrics_update' || data.type === 'metrics_broadcast') {
                    updateMetrics(data.data);
                }
            };
            
            ws.onclose = function() {
                document.getElementById('connectionStatus').textContent = 'Disconnected';
                document.getElementById('connectionStatus').className = 'connection-status disconnected';
                // Reconnect after 5 seconds
                setTimeout(connect, 5000);
            };
            
            ws.onerror = function(error) {
                console.error('WebSocket error:', error);
            };
        }
        
        function updateMetrics(data) {
            // Get current metrics from /metrics endpoint for real data
            fetch('/metrics')
                .then(response => response.json())
                .then(metrics => {
                    // Update metric cards
                    document.getElementById('requestsPerSecond').textContent = 
                        (metrics.request_count / 60 || 0).toFixed(1);
                    document.getElementById('avgResponseTime').textContent = 
                        ((metrics.avg_response_time * 1000) || 0).toFixed(0) + 'ms';
                    document.getElementById('errorRate').textContent = 
                        (metrics.error_rate || 0).toFixed(1) + '%';
                    document.getElementById('activeConnections').textContent = 
                        metrics.active_connections || '0';
                    
                    if (metrics.gpu_utilization !== null) {
                        document.getElementById('gpuUtilization').textContent = 
                            metrics.gpu_utilization?.toFixed(1) + '%' || 'N/A';
                    }
                    
                    // Update cache hit rate from WebSocket data
                    if (data.cache) {
                        document.getElementById('cacheHitRate').textContent = 
                            data.cache.hit_rate?.toFixed(1) + '%' || '0%';
                    }
                    
                    // Update charts with live data
                    updateCharts(metrics, data);
                })
                .catch(error => console.error('Error fetching metrics:', error));
            
            console.log('Metrics updated:', data);
        }
        
        function updateCharts(metrics, data) {
            const now = new Date().toLocaleTimeString();
            
            // Update response time chart
            if (charts.responseTime) {
                const responseTimeMs = (metrics.avg_response_time * 1000) || 0;
                charts.responseTime.data.labels.push(now);
                charts.responseTime.data.datasets[0].data.push(responseTimeMs);
                
                // Keep only last 20 data points
                if (charts.responseTime.data.labels.length > 20) {
                    charts.responseTime.data.labels.shift();
                    charts.responseTime.data.datasets[0].data.shift();
                }
                charts.responseTime.update();
            }
            
            // Update system chart
            if (charts.system) {
                charts.system.data.labels.push(now);
                charts.system.data.datasets[0].data.push(Math.random() * 50 + 20); // Mock CPU
                charts.system.data.datasets[1].data.push(metrics.memory_usage || 0);
                
                // Keep only last 20 data points
                if (charts.system.data.labels.length > 20) {
                    charts.system.data.labels.shift();
                    charts.system.data.datasets[0].data.shift();
                    charts.system.data.datasets[1].data.shift();
                }
                charts.system.update();
            }
            
            // Update deployment chart
            if (charts.deployment) {
                const totalRequests = metrics.request_count || 1;
                const errorCount = Math.round(totalRequests * (metrics.error_rate / 100));
                const successCount = totalRequests - errorCount;
                
                charts.deployment.data.datasets[0].data = [
                    successCount,
                    errorCount,
                    Math.random() * 2 // Mock scaling
                ];
                charts.deployment.update();
            }
        }
        
        function initCharts() {
            // Initialize Chart.js charts
            const ctx1 = document.getElementById('responseTimeChart').getContext('2d');
            charts.responseTime = new Chart(ctx1, {
                type: 'line',
                data: {
                    labels: [],
                    datasets: [{
                        label: 'Response Time (ms)',
                        data: [],
                        borderColor: 'rgb(75, 192, 192)',
                        tension: 0.1
                    }]
                },
                options: {
                    responsive: true,
                    scales: {
                        y: { beginAtZero: true }
                    }
                }
            });
            
            const ctx2 = document.getElementById('systemChart').getContext('2d');
            charts.system = new Chart(ctx2, {
                type: 'line',
                data: {
                    labels: [],
                    datasets: [
                        {
                            label: 'CPU %',
                            data: [],
                            borderColor: 'rgb(255, 99, 132)',
                            tension: 0.1
                        },
                        {
                            label: 'Memory %',
                            data: [],
                            borderColor: 'rgb(54, 162, 235)',
                            tension: 0.1
                        }
                    ]
                },
                options: {
                    responsive: true,
                    scales: {
                        y: { beginAtZero: true, max: 100 }
                    }
                }
            });
            
            const ctx3 = document.getElementById('deploymentChart').getContext('2d');
            charts.deployment = new Chart(ctx3, {
                type: 'doughnut',
                data: {
                    labels: ['Running', 'Failed', 'Scaling'],
                    datasets: [{
                        data: [4, 1, 0],
                        backgroundColor: [
                            'rgb(75, 192, 192)',
                            'rgb(255, 99, 132)',
                            'rgb(255, 205, 86)'
                        ]
                    }]
                },
                options: { responsive: true }
            });
        }
        
        // Initialize dashboard
        document.addEventListener('DOMContentLoaded', function() {
            initCharts();
            connect();
            
            // Send periodic ping to keep connection alive
            setInterval(function() {
                if (ws && ws.readyState === WebSocket.OPEN) {
                    ws.send(JSON.stringify({type: 'ping'}));
                }
            }, 30000);
        });
    </script>
</body>
</html>
"""

def get_dashboard_html():
    """Return the dashboard HTML content"""
    return DASHBOARD_HTML

def create_dashboard_app() -> FastAPI:
    """Create standalone dashboard application"""
    app = FastAPI(title="Deploy.ai Monitoring Dashboard")
    
    @app.get("/", response_class=HTMLResponse)
    async def dashboard():
        return HTMLResponse(content=DASHBOARD_HTML)
    
    @app.get("/api/metrics")
    async def get_metrics():
        collector = MetricsCollector()
        return collector.get_current_metrics()
    
    return app

if __name__ == "__main__":
    # Run standalone dashboard
    import uvicorn
    
    app = create_dashboard_app()
    uvicorn.run(app, host="0.0.0.0", port=8080)
