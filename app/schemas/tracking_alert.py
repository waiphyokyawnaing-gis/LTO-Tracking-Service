from pydantic import BaseModel
from datetime import datetime
from typing import Optional

class AlertResponse(BaseModel):
    id: int
    lto_id: int
    alert_type: str
    severity: str
    start_time: datetime
    end_time: Optional[datetime]
    duration_sec: int
    status: str
    tracking_latitude: Optional[float]
    tracking_longitude: Optional[float]

    class Config:
        from_attributes = True