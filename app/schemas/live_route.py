from datetime import date, datetime
from typing import Any, Optional, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.tracking import HistoryPointResponse
from typing import TypeAlias

OSRMCoordinate: TypeAlias = tuple[float, float]


class MultiLineStringGeometry(BaseModel):
    type: Literal["MultiLineString"] = "MultiLineString"

    # GeoJSON coordinate order: [longitude, latitude]
    coordinates: list[list[list[float]]]

class BatchLiveRouteRequest(BaseModel):
    personTrackedIds: list[int] = Field(
        ...,
        min_length=1,
        max_length=500,
        description="List of tracked person/employee IDs",
    )
    targetDate: date = Field(
        ...,
        description="Target date (YYYY-MM-DD) for live route lookup",
    )

    @field_validator("personTrackedIds")
    @classmethod
    def deduplicate_and_validate_ids(cls, values: list[int]) -> list[int]:
        if any(person_id <= 0 for person_id in values):
            raise ValueError("All personTrackedIds must be positive integers")
        # Preserve order while removing duplicate IDs
        return list(dict.fromkeys(values))

class UpdatedRouteResponse(BaseModel):
    personTracked: int
    planDate: date
    routePlanId: Optional[int] = None
    startTime: Optional[datetime] = None
    endTime: Optional[datetime] = None
    total_distance_m: float = 0.0
    actual_moving_time_sec: float = 0.0
    average_speed_kmh: Optional[float] = None
    trackingPointCount: int = 0
    route_geom: Optional[MultiLineStringGeometry] = None

class LiveRouteResponse(BaseModel):

    Route: "UpdatedRouteResponse"

    # tracking_points: list[HistoryPointResponse]

    # Ready-to-use OSRM coordinates
    osrm_coordinates: list[OSRMCoordinate] = Field(
        default_factory=list    
    )

class BatchLiveRouteItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    personTracked: int
    route: dict[str, Any] | LiveRouteResponse


class BatchLiveRouteResponse(BaseModel):
    targetDate: date
    totalCount: int
    items: list[LiveRouteResponse]



class HistoryPointResponse(BaseModel):

    trackingLatitude: float
    trackingLongitude: float

    trackingAccuracy: Optional[float] = None

    calculated_speed_kmh: Optional[float] = None
    movement_status: Optional[str] = None

    trackingHeading: Optional[float] = None
    batteryPercentage: Optional[float] = None

    dtTracked: datetime

    # OSRM coordinate format
    coordinates: OSRMCoordinate





