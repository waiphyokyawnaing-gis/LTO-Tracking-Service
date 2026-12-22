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
    suspicious_client,
    replay,
    plan_vs_actual)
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

openapi_tags = [
    {
        "name": "1. Tracking API",
        "description": "GPS tracking data ingestion, real-time movement monitoring, tracking event classification, and field staff location services."
    },
    {
        "name": "2. Route Planning API",
        "description": "Daily route generation, travel mode selection, route optimization, route submission, review, approval, and route visualization."
    },
    {
        "name": "3. Route Replay API",
        "description": "Historical GPS route reconstruction, road-network matching, GPS point interpolation, and historical movement playback."
    },
    {
    "name": "4. Stop Detection API",
    "description": "Detects and analyzes field staff stopping activities using GPS tracking records, movement status, elapsed time, and spatial distance thresholds."
    },
    {
    "name": "5. Tracking Offline/Alert Monitoring API",
    "description": "APIs for monitoring, detecting, managing, and analyzing offline GPS tracking activities of field employees."
    }
]

app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.1.0",
    description=(
        """
# Event-Driven Real-Time LTO Tracking Engine

The **LTO Tracking Service** is an intelligent, event-driven geospatial tracking and operational management platform designed to monitor, analyze, optimize, and manage field operations in real time.

Built with **FastAPI, PostgreSQL, PostGIS, OSRM, Redis, and APScheduler**, the system provides a centralized backend for GPS tracking, location intelligence, automated route planning, movement analysis, field activity monitoring, and geospatial risk detection.

The platform processes incoming GPS tracking data, evaluates movement events, identifies operational delays, reconstructs travel routes, and generates actionable insights to support field workforce management and business decision-making.

It integrates real-time location processing with spatial database operations and routing intelligence to transform raw GPS coordinates into meaningful operational information.

---

## Core Capabilities

- **Real-Time GPS Tracking:** Receive, validate, process, and store GPS location updates from field personnel.
- **Event-Driven Tracking Analysis:** Identify and classify tracking events, including normal movement, delayed movement, offline periods, GPS jumps, tracking gaps, and distance-based updates.
- **Route Reconstruction and Replay:** Reconstruct historical movement paths, match GPS points against road networks, and interpolate missing route points for smooth historical playback.
- **Intelligent Route Planning:** Generate optimized daily field visit plans using spatial analysis, nearest-neighbor algorithms, route optimization, and OSRM routing services.
- **Route and Travel Estimation:** Calculate travel distances, estimated durations, transportation modes, and optimized travel sequences.
- **Current Route Monitoring:** Generate and monitor active field routes based on tracking activity and operational assignments.
- **Stop and Visit Detection:** Analyze movement and stationary periods to identify potential stops and field visit activities.
- **Geospatial Service Area Analysis:** Identify nearby unplanned contracts and calculate distance- or duration-based service areas.
- **Suspicious Client Detection:** Identify potentially suspicious client locations through spatial proximity analysis, staff movement patterns, behavioral indicators, and business rules.
- **Operational Analytics:** Provide tracking statistics, route performance indicators, movement summaries, and field activity insights.
- **Automated Background Processing:** Execute scheduled tracking analysis, offline detection, route generation, and other operational processes.

---

## Technology Stack

| Component | Technology |
|---|---|
| Backend Framework | FastAPI |
| Database | PostgreSQL |
| Geospatial Database | PostGIS |
| Routing Engine | OSRM (Open Source Routing Machine) |
| Caching and Event Infrastructure | Redis |
| Background Scheduling | APScheduler |
| Geospatial Processing | Spatial SQL, PostGIS Geography and Geometry |
| API Documentation | OpenAPI / Swagger UI |

---

## System Objective

The primary objective of the LTO Tracking Service is to establish a reliable, scalable, and intelligent geospatial infrastructure that improves field workforce visibility, operational efficiency, route utilization, client location intelligence, and data-driven decision-making.

The system transforms raw GPS tracking information into structured movement events, optimized routes, geospatial insights, and operational intelligence through an integrated real-time processing architecture.

---

## System Development and Ownership

**Project Supervisors:** ZAYAR PHYO and HEIN THURA

**Designed and Developed By:** WAI PHYO KYAW NAING

**Team:** IT APP

**Organization:** Rent2Own Myanmar

This platform is designed and developed to integrate geospatial intelligence, real-time GPS tracking, route optimization, and operational analytics into a centralized field workforce management system.

---

**© 2026 Wai Phyo Kyaw Naing. All rights reserved.**
    """),
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True},
    openapi_tags=openapi_tags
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
app.include_router(route_plan.router)
app.include_router(replay.router)
app.include_router(stops.router)
app.include_router(tracking_alert.router)
# app.include_router(service_area.router)
app.include_router(field_visit.router)
app.include_router(tracking_route.router)
app.include_router(assign_contract.router)
app.include_router(suspicious_client.router)
app.include_router(plan_vs_actual.router)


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