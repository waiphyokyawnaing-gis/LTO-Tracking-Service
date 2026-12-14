from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime, date
from app.core.constants import (
    PlanStatus, PlanStopStatus,  StopType,
     TravelMode, RouteMode,
     HomeLocationStatus)

#     ____     ___   ___   __ __    ___  _____ ______ 
#    |    \   /  _] /   \ |  T  T  /  _]/ ___/|      T
#    |  D  ) /  [_ Y     Y|  |  | /  [_(   \_ |      |
#    |    / Y    _]|  Q  ||  |  |Y    _]\__  Tl_j  l_j
#    |    \ |   [_ |     ||  :  ||   [_ /  \ |  |  |  
#    |  .  Y|     Tl     |l     ||     T\    |  |  |  
#    l__j\_jl_____j \__,_j \__,_jl_____j \___j  l__j  
#                                                     

class Location(BaseModel):
    latitude: float
    longitude: float

class CreateRoutePlanRequest(BaseModel):
    planBy: int
    planDate: date
    travelMode: TravelMode 
    startLocation: Location

class SelectStops(BaseModel):
    selectionOrder: int
    caseId: int

class StopStatus(BaseModel):
    planStopId: int = Field(
        ...,
        description="Unique ID of the route plan stop.",
        examples=[1]
    )

    stopStatus: PlanStopStatus = Field(
        ...,
        description=(
            "Stop review status: "
            "PND = Pending, "
            "APR = Approved, "
            "REJ = Rejected."
        ),
        examples=["APR"]
    )


class PlanAuditRequest(BaseModel):
    reviewBy: int
    routePlanId: int
    stop_list: List[StopStatus]

class AddPlanStopsRequest(BaseModel):
    routePlanId: int = Field(..., description="The temporary ID generated during the preview phase")
    routeMode: RouteMode
    caseList: list[SelectStops]

class RouteStopSchema(BaseModel):
    stopType: StopType = Field(..., description="0 for START, 1 for CONTRACT")
    selectionOrder: Optional[int] = Field(None, description="The order selected by LTO. NULL for START.")
    sequenceNo: int = Field(..., description="The final optimized order. 0 for START.")
    
    caseId: Optional[int] = Field(None, description="NULL if stopType is START")
    
    planLatitude: float = Field(..., ge=-90, le=90)
    planLongitude: float = Field(..., ge=-180, le=180)
    
    homeLocationStatus: Optional[HomeLocationStatus] = None
    visitDuration_sec: int = Field(..., ge=0, description="Pre-calculated visit duration")

    class Config:
        from_attributes = True

class RouteSegmentSchema(BaseModel):
    sequenceNo: int = Field(..., description="Matches the sequence_no of the destination stop")
    distance_m: float = Field(..., ge=0, description="Travel distance in meters")
    duration_sec: int = Field(..., ge=0, description="Travel duration in seconds")
    
    # Passing the WKT (Well-Known Text) directly from the preview response 
    # saves backend processing time during the save operation.
    geom_wkt: str = Field(..., description="LineString in WKT format (e.g., 'SRID=4326;LINESTRING(...)')")

    class Config:
        from_attributes = True

class RouteConfirmRequest(BaseModel):
    planBy: int
    planDate: date
    routePlanId: int = Field(..., description="The temporary ID generated during the preview phase")
    travelMode: TravelMode
    routeMode: RouteMode
    sequenceChanged: bool
    totalDistance_m: float
    totalTravelDuration_sec: float
    totalVisitDuration_sec: float
    totalDuration_sec: float
    
    stops: List[RouteStopSchema] = Field(
        ..., 
        min_length=1, 
        description="List of stops including the START location"
    )
    segments: List[RouteSegmentSchema] = Field(
        ..., 
        description="List of route segments. Should be len(stops) - 1"
    )

class ReviewPlansRequest(BaseModel):

    Reviewers: list[int]

#     ____     ___  _____ ____    ___   ____    _____   ___ 
#    |    \   /  _]/ ___/|    \  /   \ |    \  / ___/  /  _]
#    |  D  ) /  [_(   \_ |  o  )Y     Y|  _  Y(   \_  /  [_ 
#    |    / Y    _]\__  T|   _/ |  O  ||  |  | \__  TY    _]
#    |    \ |   [_ /  \ ||  |   |     ||  |  | /  \ ||   [_ 
#    |  .  Y|     T\    ||  |   l     !|  |  | \    ||     T
#    l__j\_jl_____j \___jl__j    \___/ l__j__j  \___jl_____j
#                                                           


class StopResponse(BaseModel):
    planStopId: int
    sequenceNo: Optional[int]
    caseId: str
    travelDistance_m: float
    travelDuration_sec: int
    visitDuration_sec: int
    stopStatus: PlanStopStatus

    class Config:
        from_attributes = True

class RoutePlanCreateResponse(BaseModel):
    planBy: int
    routePlanId: int = Field(..., description="The temporary ID generated during the preview phase")
    planDate: datetime
    stopType: StopType
    stopStatus: PlanStopStatus
    sequenceNo: int
    travelMode: TravelMode
    planLatitude: float
    planLongitude: float

class RoutePreviewResponse(BaseModel):
    planBy: int
    planDate: date
    routePlanId: int = Field(..., description="The temporary ID generated during the preview phase")
    travelMode: TravelMode
    routeMode: RouteMode
    sequenceChanged: bool
    totalDistance_m: float
    totalTravelDuration_sec: float
    totalVisitDuration_sec: float
    totalDuration_sec: float
    stops: List[RouteStopSchema] = Field(
            ..., 
            min_length=1, 
            description="List of stops including the START location"
        )
    segments: List[RouteSegmentSchema] = Field(
            ..., 
            description="List of route segments. Should be len(stops) - 1"
        )