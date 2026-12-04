from pydantic import BaseModel
from datetime import datetime
from typing import Optional

class StopResponse(BaseModel):
    id: int
    personTracked: int
    latitude: float
    longitude: float
    startTime: datetime
    endTime: Optional[datetime]
    duration_sec: int
    status: str
    eventType: str

    class Config:
        from_attributes = True