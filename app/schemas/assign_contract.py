from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.utils.datetime import to_myanmar_naive
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

HomeLocationStatusType = Literal["ACTUAL_HOME", "WARD_VILLAGE"]


class LtoAssignContractCreate(BaseModel):
    assignedTo: int
    assignedDate: datetime
    contractId: int
    caseId: Optional[int] = None
    homeLatitude: Optional[float] = None
    homeLongitude: Optional[float] = None
    homeLocationStatus: HomeLocationStatusType
    verified: Optional[bool] = None
    dueDate: Optional[datetime] = None
    businessPriority: Optional[int] = None

    @field_validator("assignedDate", "dueDate", mode="after")
    @classmethod
    def normalize_datetimes(cls, value: datetime | None) -> datetime | None:
        return to_myanmar_naive(value)


class LtoAssignContractResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    assignedTo: int
    assignedDate: datetime
    contractId: int
    caseId: Optional[int] = None
    homeLatitude: Optional[float] = None
    homeLongitude: Optional[float] = None
    homeLocationStatus: str
    verified: Optional[bool] = None
    dueDate: Optional[datetime] = None
    businessPriority: Optional[int] = None
    createdAt: datetime
    updatedAt: datetime


class LtoAssignContractDeleteRequest(BaseModel):
    caseIds: list[int] = Field(..., min_length=1, description="List of caseIds to delete")


class LtoAssignContractDeleteResponse(BaseModel):
    status: str
    deletedCount: int
    requestedCaseIds: list[int]