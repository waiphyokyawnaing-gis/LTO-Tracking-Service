from pydantic import BaseModel
from datetime import datetime
from typing import Optional

class AlertResponse(BaseModel):
    id: int
    personTracked: int
    alertType: str
    severity: str
    startTime: datetime
    endTime: Optional[datetime]
    duration_sec: int
    status: str
    latitude: Optional[float]
    longitude: Optional[float]
    eventType: str

    class Config:
        from_attributes = True