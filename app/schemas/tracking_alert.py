from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, Any


class AlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    personTracked: int
    alertType: Optional[str] = None
    startTime: datetime
    endTime: Optional[datetime] = None
    duration_sec: int
    status: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    eventType: str
    alertData: Optional[dict[str, Any]] = None


class OfflineLocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    alertData: AlertResponse
    origin_lat: float
    origin_lon: float
    dest_lat: float
    dest_lon: float
    curve_geom: dict[str, Any]