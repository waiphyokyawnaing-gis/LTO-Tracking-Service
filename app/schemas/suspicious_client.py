from datetime import date, datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.core.constants import TravelMode, SusipciousCulprit


ReviewStatusType = Literal["PENDING", "UNDER_REVIEW", "CONFIRMED", "DISMISSED"]


class LTOSuspiciousClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    suspiciousClientId: int
    personId: int
    visitDate: date
    caseId: int

    homeLatitude: Optional[float] = None
    homeLongitude: Optional[float] = None

    SourceType: str
    SourceId: int

    spentTimeSec: Optional[float] = None
    distanceToCaseLocation: Optional[float] = None
    requiredVisitTimeSec: Optional[float] = None
    isOnRoute: bool
    wasPlanned: bool

    distanceScore: Optional[float] = None
    durationScore: Optional[float] = None
    paymentDueScore: int
    visitHistoryScore: int
    priorityScore: Optional[int] = None

    suspicion_score: float
    suspicion_level: str
    suspicionReason: Optional[Any] = None
    algorithmVersion: Optional[str] = None

    reviewStatus: str
    reviewedBy: Optional[int] = None
    reviewedAt: Optional[datetime] = None

    created_at: datetime
    updated_at: datetime

class LTOSuspiciousClientReviewRequest(BaseModel):
    reviewStatus: ReviewStatusType
    reviewedBy: int


from datetime import date, datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.constants import TravelMode

FeatureType = Literal["POINT", "LINESTRING"]
ReviewStatusType = Literal["PENDING", "UNDER_REVIEW", "CONFIRMED", "DISMISSED"]
SuspicionLevelType = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class SuspiciousClientDetectRequest(BaseModel):
    personId: int = Field(..., gt=0, description="Field staff user ID")
    visitDate: date = Field(..., description="Tracking/visit date (YYYY-MM-DD)")
    feature_id: int = Field(
        ...,
        description="Stop ID (tbl_LitDelayOfflineTracking.id) or Route ID (tbl_LitCurrentRoutes.routeId)",
    )
    feature_type: FeatureType = Field(
        ...,
        description="Geometry type: POINT (GPS Stop) or LINESTRING (Route Segment)",
    )
    delay_time: float = Field(
        ...,
        gt=0,
        description="Stop duration or route delay difference in seconds",
    )

    # Required when feature_type == "POINT"
    latitude: Optional[float] = Field(
        default=None,
        ge=-90.0,
        le=90.0,
        description="Latitude in WGS84 (required for POINT)",
    )
    longitude: Optional[float] = Field(
        default=None,
        ge=-180.0,
        le=180.0,
        description="Longitude in WGS84 (required for POINT)",
    )

    # Required when feature_type == "LINESTRING" -> [[lon, lat], [lon, lat], ...]
    coordinates: Optional[list[tuple[float, float]]] = Field(
        default=None,
        description="Ordered [longitude, latitude] coordinate pairs (required for LINESTRING)",
    )

    sourceFeature: Optional[SusipciousCulprit] = None

    # Optional override when travelMode is not stored in tbl_LitRoutePlanStops
    travelMode: Optional[TravelMode] = Field(
        default=None,
        description="Optional travel mode override: MTC, CAR, BIC, FOT, BSW",
    )

    @field_validator("feature_type", mode="before")
    @classmethod
    def normalize_feature_type(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("travelMode", mode="before")
    @classmethod
    def normalize_travel_mode(cls, value: Any) -> Any:
        if isinstance(value, str):
            cleaned = value.strip().upper()
            return cleaned if cleaned else None
        return value

    @model_validator(mode="after")
    def validate_geometry_inputs(self) -> "SuspiciousClientDetectRequest":
        if self.feature_type == "POINT":
            if self.latitude is None or self.longitude is None:
                raise ValueError(
                    "latitude and longitude are required when feature_type is 'POINT'"
                )
        elif self.feature_type == "LINESTRING":
            if not self.coordinates or len(self.coordinates) < 2:
                raise ValueError(
                    "coordinates with at least 2 [lon, lat] points are required when feature_type is 'LINESTRING'"
                )
            for idx, (lon, lat) in enumerate(self.coordinates):
                if not (-180.0 <= lon <= 180.0):
                    raise ValueError(
                        f"coordinates[{idx}] longitude {lon} must be between -180 and 180"
                    )
                if not (-90.0 <= lat <= 90.0):
                    raise ValueError(
                        f"coordinates[{idx}] latitude {lat} must be between -90 and 90"
                    )
        return self


class LTOSuspiciousClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    suspiciousClientId: int
    personId: int
    visitDate: date
    caseId: int

    homeLatitude: Optional[float] = None
    homeLongitude: Optional[float] = None

    SourceType: str
    SourceId: int

    spentTimeSec: Optional[float] = None
    distanceToCaseLocation: Optional[float] = None
    requiredVisitTimeSec: Optional[float] = None
    isOnRoute: bool
    wasPlanned: bool

    distanceScore: Optional[float] = None
    durationScore: Optional[float] = None
    paymentDueScore: int
    visitHistoryScore: int
    priorityScore: Optional[int] = None

    suspicion_score: float
    suspicion_level: str
    suspicionReason: Optional[dict[str, Any]] = None
    algorithmVersion: Optional[str] = None

    reviewStatus: str
    reviewedBy: Optional[int] = None
    reviewedAt: Optional[datetime] = None

    created_at: datetime
    updated_at: datetime


class SuspiciousClientDetectResponse(BaseModel):
    status: str
    personId: int
    visitDate: date
    feature_id: int
    feature_type: FeatureType
    travelMode: str
    delay_time_sec: float
    buffer_radius_m: float
    contractsInBufferCount: int
    candidateCount: int
    createdCount: int
    updatedCount: int
    suspiciousClients: list[LTOSuspiciousClientResponse]