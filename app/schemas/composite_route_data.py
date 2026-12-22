from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ============================================================
# BASE SCHEMA
# ============================================================
class BaseSchema(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )


# ============================================================
# REQUEST SCHEMAS (Single & Batch)
# ============================================================
class BatchCompositeRouteRequest(BaseSchema):
    person_tracked_ids: list[int] = Field(
        ...,
        min_length=1,
        max_length=500,
        description="List of tracked person/employee IDs",
    )
    tracking_date: date = Field(..., description="Target date (YYYY-MM-DD)")

    @field_validator("person_tracked_ids")
    @classmethod
    def deduplicate_and_validate_ids(cls, values: list[int]) -> list[int]:
        if any(pid <= 0 for pid in values):
            raise ValueError("All person_tracked_ids must be positive integers")
        return list(dict.fromkeys(values))


# ============================================================
# GEOJSON GEOMETRIES
# ============================================================
class LineStringGeometry(BaseSchema):
    """GeoJSON LineString ([longitude, latitude])."""

    type: Literal["LineString"] = "LineString"
    coordinates: list[list[float]] = Field(
        default_factory=list,
        description="Coordinates in [longitude, latitude] order.",
    )


class MultiLineStringGeometry(BaseSchema):
    """GeoJSON MultiLineString ([longitude, latitude])."""

    type: Literal["MultiLineString"] = "MultiLineString"
    coordinates: list[list[list[float]]] = Field(
        default_factory=list,
        description="Multiple lines in [longitude, latitude] order.",
    )


# ============================================================
# ROUTE LAYER
# ============================================================
class RouteLayer(BaseSchema):
    """Employee movement route information (CONTINUOUS or JUMP)."""

    route_id: int  # 0 indicates unsaved latest 20-min live segment
    route_status: str = "continuous"  # "continuous" | "jump"
    start_tracking_id: Optional[int] = None
    end_tracking_id: Optional[int] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    distance_m: float = 0.0
    duration_sec: float = 0.0
    average_speed_kmh: float = 0.0
    tracking_point_count: int = 0
    route_geom: Optional[MultiLineStringGeometry] = None


# ============================================================
# CURRENT LOCATION LAYER (from TrackingCurrent)
# ============================================================
class CurrentLocation(BaseSchema):
    """Latest real-time employee GPS position."""

    person_tracked: int
    current_latitude: float
    current_longitude: float
    tracking_accuracy: float
    tracking_speed: Optional[float] = None
    tracking_heading: Optional[int] = None
    battery_percentage: Optional[int] = None
    travel_mode: Optional[str] = None
    dt_tracked: datetime
    dt_updated: datetime


# ============================================================
# STOP LAYER
# ============================================================
class StopPoint(BaseSchema):
    """Employee stationary location information."""

    stop_id: int
    latitude: float
    longitude: float
    start_time: datetime
    end_time: Optional[datetime] = None
    duration_sec: int = 0
    status: str
    event_type: str


class StopLayer(BaseSchema):
    stop_points: list[StopPoint] = Field(default_factory=list)


# ============================================================
# OFFLINE & OPEN OFFLINE LAYERS
# ============================================================
class OfflinePoint(BaseSchema):
    """Employee offline tracking event."""

    offline_id: int
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    start_time: datetime
    end_time: Optional[datetime] = None
    duration_sec: int = 0
    status: str
    event_type: str
    alert_type: Optional[str] = None


class OfflineLocation(BaseSchema):
    """Offline event with origin, destination, and curved geometry."""

    offline_data: OfflinePoint
    origin_latitude: float
    origin_longitude: float
    destination_latitude: float
    destination_longitude: float
    curve_geom: Optional[LineStringGeometry] = None


class OfflineLayer(BaseSchema):
    """Collection of offline events and their geometries."""

    offline_locations: list[OfflineLocation] = Field(default_factory=list)


class OpenOfflineLayer(BaseSchema):
    """Currently active (status='OPEN') offline/delay alerts."""

    open_offline_events: list[OfflinePoint] = Field(default_factory=list)


# ============================================================
# SUBMISSION LOCATION LAYER
# ============================================================
class SubmissionPoint(BaseSchema):
    """GPS location captured when a field visit is submitted."""

    latitude: Optional[float] = None
    longitude: Optional[float] = None
    submit_timestamp: datetime


class SubmissionLocationLayer(BaseSchema):
    submission_locations: list[SubmissionPoint] = Field(default_factory=list)


# ============================================================
# PHOTO LOCATION LAYER
# ============================================================
class PhotoPoint(BaseSchema):
    """GPS location extracted from a submitted field photo."""

    latitude: Optional[float] = None
    longitude: Optional[float] = None
    photo_timestamp: datetime
    photo_url: Optional[str] = None


class PhotoLocationLayer(BaseSchema):
    photo_locations: list[PhotoPoint] = Field(default_factory=list)


# ============================================================
# FIELD VISIT BUSINESS RECORDS
# ============================================================
class FieldVisitLog(BaseSchema):
    """Field visit submission and photo business record."""

    id: int
    journal_id: int
    plan_stop_id: Optional[int] = None
    case_id: int
    collection_type: str
    photo_status: str
    submit_location: Optional[SubmissionPoint] = None
    photo_location: Optional[PhotoPoint] = None


# ============================================================
# COMPOSITE MAP LAYERS
# ============================================================
class CompositeMapLayers(BaseSchema):
    """All geospatial layers required for daily/live map visualization."""

    route: list[RouteLayer] = Field(default_factory=list)
    jump_route: list[RouteLayer] = Field(default_factory=list)
    current_location: Optional[CurrentLocation] = None
    stop: StopLayer = Field(default_factory=StopLayer)
    offline: OfflineLayer = Field(default_factory=OfflineLayer)
    open_offline: OpenOfflineLayer = Field(default_factory=OpenOfflineLayer)
    submit_location: SubmissionLocationLayer = Field(default_factory=SubmissionLocationLayer)
    photo_location: PhotoLocationLayer = Field(default_factory=PhotoLocationLayer)


# ============================================================
# COMPOSITE ROUTE RESPONSE
# ============================================================
class CompositeRouteData(BaseSchema):
    """Complete daily/live employee tracking summary, map layers, and visits."""

    person_tracked: int
    tracking_date: date

    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    last_tracked_at: Optional[datetime] = None

    # Field visit statistics
    total_submission_count: int = 0
    total_photo_location_count: int = 0

    # Stop statistics
    total_stop_location_count: int = 0
    total_stop_duration_sec: int = 0

    # Offline statistics
    total_offline_location_count: int = 0
    total_offline_duration_sec: float = 0.0
    total_open_offline_count: int = 0
    is_currently_offline: bool = False

    # Route statistics
    total_distance_m: float = 0.0
    total_elapsed_duration_sec: float = 0.0

    # Geospatial visualization
    map_layers: CompositeMapLayers = Field(default_factory=CompositeMapLayers)

    # Business activity records
    field_visits: list[FieldVisitLog] = Field(default_factory=list)


class BatchCompositeRouteResponse(BaseSchema):
    tracking_date: date
    total_count: int
    items: list[CompositeRouteData] = Field(default_factory=list)