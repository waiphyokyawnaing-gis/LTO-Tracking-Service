from datetime import datetime
from pydantic import BaseModel
from typing import Optional
from pydantic import BaseModel, ConfigDict
from app.core.constants import *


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


class SubmissionLocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    journalId: int
    planStopId: Optional[int] = None
    submitBy: int
    caseId: int
    photoStatus: str
    submitLatitude: float
    submitLongitude: float
    submitAccuracy: float
    submitTimestamp: datetime
