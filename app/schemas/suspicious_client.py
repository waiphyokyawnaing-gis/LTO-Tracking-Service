from datetime import date, datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict
from typing import Literal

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