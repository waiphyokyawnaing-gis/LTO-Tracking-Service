from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import json
import logging

from app.config import settings
from app.database import engine, Base
from app.routers import (
    tracking, 
    field_visit, 
    route_plan, 
    service_area,
    stops,
    tracking_alert,
    tracking_route,
    assign_contract,
    suspicious_client)
from app.scheduler.scheduler import start_scheduler, scheduler
from app.services.websocket_manager import ws_manager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("main")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Auto create tables for development
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    await ws_manager.startup()
    logger.info("Starting background scheduler...")
    start_scheduler()

    yield

    logger.info("Shutting down background scheduler...")
    scheduler.shutdown(wait=False)
    await ws_manager.shutdown()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.1.0",
    description=(
        "Event-Driven Real-Time LTO Tracking Engine.\n\n"
        "Auth: click **Authorize**, paste API key only into `X-API-Key` "
        "(do not include the header name)."
    ),
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True},
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# Register all Routers
app.include_router(tracking.router)
app.include_router(stops.router)
app.include_router(tracking_alert.router)
app.include_router(service_area.router)
app.include_router(route_plan.router)
app.include_router(field_visit.router)
app.include_router(tracking_route.router)
app.include_router(assign_contract.router)
app.include_router(suspicious_client.router)


# Real-time Controller Map Dashboard WebSocket Connection
@app.websocket("/ws/tracking")
async def websocket_tracking_endpoint(websocket: WebSocket):
    """
    WebSocket Connection for Controller Live Dashboard
    Supports subscribing/unsubscribing to specific LTO IDs.
    """
    await ws_manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                payload = json.loads(data)
                action = payload.get("action")
                lto_id = payload.get("lto_id")

                if action == "subscribe" and lto_id:
                    ws_manager.subscribe_to_lto(websocket, int(lto_id))
                    await websocket.send_json({"event": "subscribed", "lto_id": lto_id})

                elif action == "unsubscribe" and lto_id:
                    ws_manager.unsubscribe_from_lto(websocket, int(lto_id))
                    await websocket.send_json({"event": "unsubscribed", "lto_id": lto_id})

            except json.JSONDecodeError:
                pass

    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)

@app.get("/ws/tracking/info", tags=["Real-Time WebSockets"])
async def websocket_info():
    """
    WebSocket Documentation Reference
    URL: ws://localhost:8000/ws/tracking
    
    Available Actions:
      - Subscribe: {"action": "subscribe", "lto_id": 1001}
      - Unsubscribe: {"action": "unsubscribe", "lto_id": 1001}
    """
    return {
        "websocket_url": "ws://localhost:8000/ws/tracking",
        "protocol": "WebSocket",
        "supported_actions": ["subscribe", "unsubscribe"]
    }

@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "scheduler_active": scheduler.running
    }