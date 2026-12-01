from pydantic import BaseModel, Field, model_validator
from typing import Optional, List, Literal, Dict, Any



#1. REQUEST SCHEMA

class ContractLocation(BaseModel):
    caseId: int = Field(..., description="Unique identifier for the case")
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)

    distance_m: Optional[float] = None  # meters
    duration_sec: Optional[float] = None  # seconds

class ServiceAreaRequest(BaseModel):
    userId: int = Field(..., description="Unique identifier for the user making the request")
    caseId: Optional[int] = Field(None, description="Unique identifier for the case (optional)")
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude of client location")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude of client location")
    mode: Literal["distance", "duration"] = Field(..., description="'distance' in meters or 'duration' in seconds")
    values: List[float] = Field(..., min_length=1, description="Interval boundaries (e.g. [500, 1000, 1500])")


    @model_validator(mode="after")
    def sort_values(self):
        # Sort thresholds ascending (e.g. 500, 1000, 1500)
        self.values = sorted(self.values)
        return self

#2. RESPONSE SCHEMA

class GeometryPolygon(BaseModel):
    type: str = "Polygon"
    coordinates: List[List[List[float]]]

class Feature(BaseModel):
    type: str = "Feature"
    properties: Dict[str, Any]
    geometry: GeometryPolygon

class FeatureCollection(BaseModel):
    type: str = "FeatureCollection"
    features: List[Feature]
