from fastapi import FastAPI, Request, Response, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List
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
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from sqlalchemy.orm import Session
from . import models, database

models.Base.metadata.create_all(bind=database.engine)

trace.set_tracer_provider(TracerProvider())
tracer = trace.get_tracer(__name__)

otlp_exporter = OTLPSpanExporter(endpoint="http://tempo:4318/v1/traces")
span_processor = BatchSpanProcessor(otlp_exporter)
trace.get_tracer_provider().add_span_processor(span_processor)

# Создание директории для логов
Path("/var/log/fastapi").mkdir(parents=True, exist_ok=True)

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('/var/log/fastapi/app.log'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

app = FastAPI(title="E-commerce Monitoring Platform")

# Автоматическая инструментация FastAPI для трейсинга
FastAPIInstrumentor.instrument_app(app)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# Метрики Prometheus
REQUEST_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ['method', 'endpoint']
)

REQUEST_COUNT = Counter(
    'http_requests_total',
    'Total HTTP requests',
    ['method', 'endpoint', 'status']
)

ERROR_COUNT = Counter(
    'http_errors_total',
    'Total HTTP errors',
    ['method', 'endpoint', 'error_type'] 
)

USER_REGISTRATIONS = Counter('user_registrations_total', 'Total user registrations')
API_CALLS = Counter('api_calls_total', 'Total API calls', ['endpoint'])

# Бизнес-метрики
PRODUCT_CREATIONS = Counter('product_creations_total', 'Total product creations')
ORDER_CREATIONS = Counter('order_creations_total', 'Total order creations')
REVENUE_TOTAL = Counter('revenue_total', 'Total revenue')
CART_ADDITIONS = Counter('cart_additions_total', 'Total cart additions')

@app.middleware('http')
async def metrics_middleware(request: Request, call_next):
    start_time = time.time()
    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception as e:
        status_code = 500
        ERROR_COUNT.labels(
            method=request.method,
            endpoint=request.url.path,
            error_type=type(e).__name__
        ).inc()
        logger.error(f"Error processing request: {e}")
        raise

    REQUEST_COUNT.labels(
        method=request.method,
        endpoint=request.url.path,
        status=status_code
    ).inc() 
    
    duration = time.time() - start_time
    REQUEST_LATENCY.labels(
        method=request.method,
        endpoint=request.url.path
    ).observe(duration)
    
    return response

# Pydantic модели для валидации
class ProductCreate(BaseModel):
    name: str
    price: float
    category: str

class OrderItemCreate(BaseModel):
    product_id: int
    quantity: int

class OrderCreate(BaseModel):
    user_id: int
    items: List[OrderItemCreate]
    total: float

# Эндпоинты
@app.get('/')
async def root():
    API_CALLS.labels(endpoint='/').inc()
    logger.info('root endpoint called')
    return {
        "message": "FastAPI E-commerce Monitoring Platform",
        "status": "healthy"
    }

@app.get('/health')
async def health_check():
    API_CALLS.labels(endpoint="/health").inc()
    return {"status": "healthy", "timestamp": time.time()}

@app.get('/metrics')
async def metrics():
    """Эндпоинт для сбора метрик Prometheus"""
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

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
    time.sleep(0.1)
    return {
        "data": "sample_data",
        "timestamp": time.time()
    }

@app.get('/error')
async def trigger_error():
    API_CALLS.labels(endpoint="/error").inc()
    raise ValueError("Test error for monitoring")

@app.post("/products")
async def create_product(product: ProductCreate, db: Session = Depends(database.get_db)):
    try:
        # Создаем продукт в БД
        db_product = models.Product(
            name=product.name,
            price=product.price,
            category=product.category
        )
        db.add(db_product)
        db.commit()
        db.refresh(db_product)
        
        # Метрика: создание продукта
        PRODUCT_CREATIONS.inc()
        logger.info(f"Product created: {db_product.name} (ID: {db_product.id})")
        
        return {"id": db_product.id, "message": "Product created"}
    
    except Exception as e:
        logger.error(f"Error creating product: {e}")
        raise HTTPException(status_code=500, detail="Failed to create product")

@app.post("/orders")
async def create_order(order: OrderCreate, db: Session = Depends(database.get_db)):
    try:
        # Создаем заказ в БД
        db_order = models.Order(
            user_id=order.user_id,
            total=order.total,
            status="created"
        )
        db.add(db_order)
        db.commit()
        db.refresh(db_order)
        
        # Создаем позиции заказа
        for item in order.items:
            db_item = models.OrderItem(
                order_id=db_order.id,
                product_id=item.product_id,
                quantity=item.quantity
            )
            db.add(db_item)
        
        db.commit()
        
        # Метрики: создание заказа и доход
        ORDER_CREATIONS.inc()
        REVENUE_TOTAL.inc(order.total)
        logger.info(f"Order created: ID {db_order.id}, Total: ${order.total}")
        
        return {"order_id": db_order.id, "message": "Order created"}
    
    except Exception as e:
        logger.error(f"Error creating order: {e}")
        raise HTTPException(status_code=500, detail="Failed to create order")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)