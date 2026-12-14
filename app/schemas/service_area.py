
from pydantic import BaseModel, Field, model_validator
from typing import Optional, List, Literal, Dict, Any, Union

# --------------------------------------------------
# 1. CONTRACT SCHEMA
# --------------------------------------------------

class ContractLocation(BaseModel):
    caseId: int = Field(...)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    distance_m: Optional[float] = None
    duration_sec: Optional[float] = None

# --------------------------------------------------
# 2. REQUEST SCHEMA
# --------------------------------------------------

class ServiceAreaRequest(BaseModel):
    userId: int
    caseId: Optional[int] = None

    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)

    mode: Literal["distance", "duration"]

    values: List[float] = Field(..., min_length=1)

    @model_validator(mode="after")
    def sort_values(self):
        self.values = sorted(self.values)
        return self

# --------------------------------------------------
# 3. GEOMETRY SCHEMAS
# --------------------------------------------------

class GeometryPolygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: List[List[List[float]]]

class GeometryMultiPolygon(BaseModel):
    type: Literal["MultiPolygon"]
    coordinates: List[List[List[List[float]]]]


# --------------------------------------------------
# 4. FEATURE SCHEMA
# --------------------------------------------------

class Feature(BaseModel):
    type: str = "Feature"
    properties: Dict[str, Any]
    geometry: GeometryPolygon

# --------------------------------------------------
# 5. FEATURE COLLECTION
# --------------------------------------------------

class FeatureCollection(BaseModel):
    type: Literal["FeatureCollection"]
    features: List[Feature]