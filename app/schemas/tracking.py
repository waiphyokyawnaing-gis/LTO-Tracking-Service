from pydantic import BaseModel
from datetime import datetime
from typing import List, Optional

class LocationUpdateSchema(BaseModel):
    trackingLatitude: float 
    trackingLongitude: float   
    trackingAccuracy: float
    trackingHeading: float | None = None
    device_speed: float | None = None
    batteryPercentage: int | None = None
    dtTracked: datetime 

class BatchLocationUpdateSchema(BaseModel):
    personTracked: int
    points: List[LocationUpdateSchema]

class CurrentLocationResponse(BaseModel):
    personTracked: int
    currentLatitude: float
    currentLongitude: float
    trackingAccuracy: float
    calculated_speed_kmh: Optional[float]
    trackingHeading: Optional[float]
    batteryPercentage: Optional[int]
    dtTracked: datetime

    class Config:
        from_attributes = True

class HistoryPointResponse(BaseModel):
    trackingLatitude: float
    trackingLongitude: float
    trackingAccuracy: float
    calculated_speed_kmh: Optional[float]
    movement_status: str
    trackingHeading: Optional[float]
    batteryPercentage: Optional[int]
    dtTracked: datetime

    class Config:
        from_attributes = True

class TrackingSummaryResponse(BaseModel):
    lto_id: int
    total_distance_meters: float
    moving_time_seconds: float
    stopped_time_seconds: float
    point_count: int
    average_speed_kmh: float
    max_speed_kmh: float