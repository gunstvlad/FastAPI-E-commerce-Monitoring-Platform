from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from prometheus_client import multiprocess, CollectorRegistry
import os
import logging
import time
from pathlib import Path 
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer(__name__)

otlp_exporter = OTLPSpanExporter(endpoint="http://tempo:4318/v1/traces")
span_processor = BatchSpanProcessor(otlp_exporter)
trace.get_tracer_provider().add_span_processor(span_processor)


Path("/var/log/fastapi").mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('/var/log/fastapi/app.log'),
        logging.StreamHandler()
    ]
)


logger = logging.getLogger(__name__)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,  # ← Исправлено: True вместо ["*"]
    allow_methods=["*"],
    allow_headers=["*"]
)

REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",  # ← Более стандартное имя
    "HTTP request duration in seconds",
    ['method', 'endpoint']
)

REQUEST_COUNT = Counter(
    'http_requests_total',  # ← Более стандартное имя
    'Total HTTP requests',
    ['method', 'endpoint', 'status']
)

ERROR_COUNT = Counter(
    'http_errors_total',  # ← Более стандартное имя
    'Total HTTP errors',
    ['method', 'endpoint', 'error_type']  # ← error_type (без 's')
)

USER_REGISTRATIONS = Counter(  # ← Множественное число
    'user_registrations_total',  # ← Исправлена опечатка
    'Total user registrations'
)

API_CALLS = Counter(
    'api_calls_total',
    'Total API calls',
    ['endpoint']
)

@app.middleware('http')
async def metrics_middleware(request: Request, call_next):
    start_time = time.time()
    try:
        response = await call_next(request)
        status_code = response.status_code  # ← Более понятное имя
    except Exception as e:
        status_code = 500
        ERROR_COUNT.labels(
            method=request.method,
            endpoint=request.url.path,
            error_type=type(e).__name__  # ← error_type (без 's')
        ).inc()
        logger.error(f"Error processing request: {e}")
        raise

    REQUEST_COUNT.labels(
        method=request.method,
        endpoint=request.url.path,
        status=status_code  # ← Используем status_code
    ).inc() 
    
    duration = time.time() - start_time
    REQUEST_LATENCY.labels(
        method=request.method,
        endpoint=request.url.path
    ).observe(duration)
    
    return response

@app.get('/')
async def root():
    API_CALLS.labels(endpoint='/').inc()
    logger.info('root endpoint called')
    return {
        "message": "FastAPI Monitoring Portfolio",
        "status": "healthy"
    }

@app.get('/health')
async def health_check():
    API_CALLS.labels(endpoint="/health").inc()
    return {"status": "healthy", "timestamp": time.time()}

# ⚠️ КРИТИЧЕСКИ ВАЖНЫЙ ЭНДПОИНТ - без него не будет работать мониторинг!
@app.get('/metrics')
async def metrics():
    """Эндпоинт для сбора метрик Prometheus"""
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

# Дополнительные эндпоинты для демонстрации
@app.post('/register')
async def register_user():
    USER_REGISTRATIONS.inc()
    API_CALLS.labels(endpoint="/register").inc()
    logger.info("User registration endpoint called")
    return {"message": "User registered successfully", "count": USER_REGISTRATIONS._value.get()}

@app.get('/api/data')
async def get_data():
    API_CALLS.labels(endpoint="/api/data").inc()
    logger.info("Data endpoint called")
    time.sleep(0.1)  # Симуляция работы
    return {
        "data": "sample_data",
        "timestamp": time.time()
    }

@app.get('/error')
async def trigger_error():
    API_CALLS.labels(endpoint="/error").inc()
    raise ValueError("Test error for monitoring")
