from datetime import datetime
from pydantic import BaseModel
from typing import Optional
from pydantic import BaseModel, ConfigDict
from app.core.constants import (
    CollectionStatus,
    CollectionType,
    PhotoStatus,
    SubmissionStatus,
    HomeLocationStatus,
    VisitVerificationStatus,
    MovementStatus
)


class LocationExtractRequest(BaseModel):
    journalId: int
    submitBy: int
    caseId: int
    collectionType: CollectionType
    photoStatus: PhotoStatus
    submitLatitude: float
    submitLongitude: float
    submitAccuracy: float
    url: str
    submitTimestamp: Optional[datetime] = None

class LocationExtractResponse(BaseModel):
    journalId: int
    planStopId: Optional[int] = None
    submitBy: int
    caseId: int
    collectionType: CollectionType
    photoStatus: PhotoStatus

    homeLocationStatus: Optional[HomeLocationStatus]
    
    photoLatitude: Optional[float]
    photoLongitude: Optional[float]
    photoAccuracy: Optional[float]
    photoTimestamp: Optional[datetime] = None
    
    submitLatitude: float
    submitLongitude: float
    submitTimestamp: Optional[datetime] = None

    homePhotoDistance_m: Optional[float]
    homeSubmitDistance_m: Optional[float]
    photoSubmitDistance_m: Optional[float]
    photoSubmitDelay_sec: Optional[int]
    
    visitVerificationStatus: VisitVerificationStatus
    movementStatus: MovementStatus
    submissionStatus: SubmissionStatus
    collectionStatus: CollectionStatus
    url: str
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None


class GeotagPhotoLocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    journalId: int
    planStopId: Optional[int] = None
    submitBy: int
    caseId: int
    photoStatus: str
    photoLatitude: Optional[float] = None
    photoLongitude: Optional[float] = None
    photoAccuracy: Optional[float] = None
    photoTimestamp: Optional[datetime] = None
    url: str = None


class SubmissionLocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    journalId: int
    planStopId: Optional[int] = None
    submitBy: int
    caseId: int
    collectionType: str
    submitLatitude: float
    submitLongitude: float
    submitAccuracy: float
    submitTimestamp: datetime

class photoLocation(BaseModel):
    photoLatitude: Optional[float] = None
    photoLongitude: Optional[float] = None
    photoTimestamp: Optional[datetime] = None

class submitLocation(BaseModel):
    submitLatitude: float
    submitLongitude: float
    submitTimestamp: datetime

class clientHomeLocation(BaseModel):
    homeLatitude: float
    homeLongitude: float
    homeLocationStatus: HomeLocationStatus

class visitLog(BaseModel):
    id: int
    journalId: int
    caseId: int
    submitBy: int
    planStopId: int | None = None
    collectionType: str
    photoStatus: str
    url: str
    submissionStatus: SubmissionStatus
    collectionStatus: CollectionStatus
    submit_location: submitLocation
    photo_location: photoLocation
    home_location: clientHomeLocation


class VisitLogSummary(BaseModel):
    submitBy: int
    total_submissions: int
    total_photos: int

    field_visit_count: int
    client_paid_count: int
    cash_collect_count: int

    first_submission: datetime | None = None
    last_submission: datetime | None = None