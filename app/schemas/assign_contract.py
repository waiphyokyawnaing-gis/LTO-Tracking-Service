from datetime import datetime
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

MYANMAR_TZ = ZoneInfo("Asia/Yangon")
HomeLocationStatusType = Literal["ACTUAL_HOME", "WARD_VILLAGE"]


def _to_naive_myanmar_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(MYANMAR_TZ).replace(tzinfo=None)
    return value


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
        return _to_naive_myanmar_dt(value)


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