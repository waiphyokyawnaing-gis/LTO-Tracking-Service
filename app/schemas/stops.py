from pydantic import BaseModel
from datetime import datetime
from typing import Optional

class StopResponse(BaseModel):
    stop_id: int
    lto_id: int
    stop_latitude: float
    stop_longitude: float
    start_time: datetime
    end_time: Optional[datetime]
    duration_sec: int
    status: str

    class Config:
        from_attributes = True