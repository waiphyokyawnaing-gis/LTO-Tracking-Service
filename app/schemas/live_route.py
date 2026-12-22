from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.constants import (
    AlertStatus,
    CollectionStatus,
    SubmissionStatus,
    TravelMode,
)


# =========================================================
# GeoJSON Helper
# =========================================================
class MultiLineStringGeometry(BaseModel):
    """GeoJSON MultiLineString geometry ([lon, lat] order)."""

    type: Literal["MultiLineString"] = "MultiLineString"
    coordinates: list[list[list[float]]]


# =========================================================
# Request Schemas (Single & Multiple personTracked)
# =========================================================
class SingleLiveRouteRequest(BaseModel):
    personTracked: int = Field(..., gt=0, description="Tracked person/employee ID")
    target_date: date = Field(..., description="Target date (YYYY-MM-DD)")


class BatchLiveRouteRequest(BaseModel):
    personTrackedIds: list[int] = Field(
        ...,
        min_length=1,
        max_length=500,
        description="List of tracked person/employee IDs",
    )
    target_date: date = Field(..., description="Target date (YYYY-MM-DD)")

    @field_validator("personTrackedIds")
    @classmethod
    def deduplicate_and_validate_ids(cls, values: list[int]) -> list[int]:
        if any(person_id <= 0 for person_id in values):
            raise ValueError("All personTrackedIds must be positive integers")
        return list(dict.fromkeys(values))


# =========================================================
# Layer Item Schemas (Frontend Map Layers)
# =========================================================
class TrackingCurrentSchema(BaseModel):
    """Mapped from tbl_LitTrackingCurrent"""

    model_config = ConfigDict(from_attributes=True)

    personTracked: int
    currentLatitude: float
    currentLongitude: float
    trackingAccuracy: float
    trackingSpeed: Optional[float] = None
    trackingHeading: Optional[int] = None
    batteryPercentage: Optional[int] = None
    travelMode: Optional[TravelMode] = None
    dtTracked: datetime
    dtUpdated: datetime


class OpenOfflineSchema(BaseModel):
    """Mapped from tbl_LitDelayOfflineTracking (status = OPEN)"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    personTracked: int
    eventType: str  # STOP / OFFLINE / GPS_DELAY
    status: AlertStatus | str
    alertType: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    startTime: datetime
    endTime: Optional[datetime] = None
    duration_sec: int = 0


class SubmitLocationSchema(BaseModel):
    """Submission coordinates from tbl_LitFieldVisit"""

    submitLatitude: float
    submitLongitude: float
    submitAccuracy: float
    submitTimestamp: datetime


class VisitLogItemSchema(BaseModel):
    """Mapped from tbl_LitFieldVisit"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    journalId: int
    planStopId: Optional[int] = None
    submitBy: int
    caseId: int
    collectionType: str  # FIELD_VISIT, CLIENT_PAID, CASH_COLLECT
    photoStatus: str
    url: str
    submissionStatus: SubmissionStatus | str | None = None
    collectionStatus: CollectionStatus | str
    submit_location: SubmitLocationSchema


class RouteGeometryLayerSchema(BaseModel):
    """Merged continuous DailyRoute + latest 20-min OSRM route"""

    routePlanId: Optional[int] = None
    startTime: Optional[datetime] = None
    endTime: Optional[datetime] = None
    total_distance_m: float = 0.0
    actual_moving_time_sec: float = 0.0
    average_speed_kmh: Optional[float] = None
    trackingPointCount: int = 0
    route_geom: Optional[MultiLineStringGeometry] = None


# =========================================================
# Summary Schema (Frontend KPI / Header Card)
# =========================================================
class VisitLogSummarySchema(BaseModel):
    total_submissions: int = 0
    total_photos: int = 0
    field_visit_count: int = 0
    client_paid_count: int = 0
    cash_collect_count: int = 0
    first_submission: Optional[datetime] = None
    last_submission: Optional[datetime] = None


class LiveRouteSummarySchema(BaseModel):
    personTracked: int
    target_date: date
    routePlanId: Optional[int] = None
    total_distance_m: float = 0.0
    actual_moving_time_sec: float = 0.0
    average_speed_kmh: Optional[float] = None
    trackingPointCount: int = 0
    open_offline_count: int = 0
    is_currently_offline: bool = False
    last_tracked_at: Optional[datetime] = None
    visit_summary: VisitLogSummarySchema = Field(default_factory=VisitLogSummarySchema)


# =========================================================
# Combined Layers Schema (Frontend Map Overlay Toggle)
# =========================================================
class LiveRouteLayersSchema(BaseModel):
    route: RouteGeometryLayerSchema
    tracking_current: Optional[TrackingCurrentSchema] = None
    open_offline: list[OpenOfflineSchema] = Field(default_factory=list)
    submit_locations: list[VisitLogItemSchema] = Field(default_factory=list)


# =========================================================
# API Response Schemas
# =========================================================
class LiveRouteResponse(BaseModel):
    """Response for individual personTracked endpoint"""

    personTracked: int
    target_date: date
    summary: LiveRouteSummarySchema
    layers: LiveRouteLayersSchema


class BatchLiveRouteResponse(BaseModel):
    """Response for multiple personTrackedIds endpoint"""

    target_date: date
    totalCount: int
    items: list[LiveRouteResponse]