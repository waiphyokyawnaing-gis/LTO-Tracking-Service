from datetime import date, datetime
from typing import Literal
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from app.core.constants import TravelMode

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


class SuspiciousClientDetectRequest(BaseModel):
    personId: int = Field(..., description="Field staff user ID")
    visitDate: date = Field(..., description="Tracking/visit date (YYYY-MM-DD)")
    feature_id: int = Field(..., description="Stop ID or Route Segment ID")
    feature_type: Literal["POINT", "LINESTRING"] = Field(
        ...,
        description="Geometry type: POINT (GPS Stop) or LINESTRING (Route Segment)",
    )
    delay_time: float = Field(
        ...,
        gt=0,
        description="Delay/stop duration in seconds",
    )

    # Required when feature_type == 'POINT'
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)

    # Required when feature_type == 'LINESTRING' -> [[lon, lat], [lon, lat], ...]
    coordinates: Optional[list[list[float]]] = Field(
        default=None,
        description="List of [longitude, latitude] pairs for LINESTRING",
    )

    # Optional override if travelMode is not found in LtoPlanStop
    travelMode: Optional[TravelMode] = Field(
        default=None,
        description="Optional travel mode override: MTC, CAR, BIC, FOT, BSW",
    )

    @field_validator("travelMode", mode="before")
    @classmethod
    def normalize_travel_mode(cls, value: str | TravelMode | None) -> str | TravelMode | None:
        if isinstance(value, str):
            return value.strip().upper()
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
            for coord in self.coordinates:
                if len(coord) < 2:
                    raise ValueError("Each coordinate must contain [longitude, latitude]")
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
    suspicionReason: Optional[Any] = None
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
    feature_type: str
    travelMode: str
    delay_time_sec: float
    buffer_radius_m: float
    contractsInBufferCount: int
    candidateCount: int
    createdCount: int
    updatedCount: int
    suspiciousClients: list[LTOSuspiciousClientResponse]