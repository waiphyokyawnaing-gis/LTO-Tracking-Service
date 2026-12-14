from datetime import date, datetime
from typing import Optional, Literal
from pydantic import BaseModel



class GeoJSONLineString(BaseModel):
    type: str = "LineString"
    coordinates: list[list[float]]


class CurrentRouteItem(BaseModel):
    routeId: int
    routeIds: list[int] = []
    routeCount: int = 1

    routePlanId: int | None = None
    personTracked: int
    routeStatus: str

    startTime: datetime | None = None
    endTime: datetime | None = None

    startTrackingId: int | None = None
    endTrackingId: int | None = None

    distance_m: float = 0.0
    actual_moving_time_sec: float = 0.0
    expected_moving_time_sec: float = 0.0
    average_speed_kmh: float | None = None
    trackingPointCount: int = 0

    dtCreated: datetime | None = None
    updatedAt: datetime | None = None

    route_geom: dict | None = None


class CurrentRouteSummaryResponse(BaseModel):
    personTracked: int
    planDate: date
    routePlanId: Optional[int] = None

    # Overall trip window
    startTime: Optional[datetime] = None
    endTime: Optional[datetime] = None

    # Distance & time summary (from CONTINUOUS route so anomalies aren't double-counted)
    total_distance_m: float = 0.0
    total_distance_km: float = 0.0
    offline_distance_m: float = 0.0
    jump_distance_m: float = 0.0

    actual_moving_time_sec: float = 0.0
    expected_moving_time_sec: float = 0.0
    average_speed_kmh: Optional[float] = None
    trackingPointCount: int = 0

    # Segment counts
    offlineSegmentCount: int = 0
    jumpSegmentCount: int = 0

    # Route geometries
    continuousRoute: Optional[CurrentRouteItem] = None
    offlineRoutes: list[CurrentRouteItem] = []
    jumpRoutes: list[CurrentRouteItem] = []

