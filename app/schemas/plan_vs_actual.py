from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class BaseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


# ============================================================
# GEOJSON GEOMETRIES
# ============================================================
class MultiLineStringGeometry(BaseSchema):
    type: Literal["MultiLineString"] = "MultiLineString"
    coordinates: list[list[list[float]]] = Field(default_factory=list)


# ============================================================
# SUMMARY (KPI & Comparison Metrics)
# ============================================================
class PlanVsActualSummary(BaseSchema):
    person_tracked: int
    target_date: date
    route_plan_id: Optional[int] = None

    # Case / Visit Counts
    plan_case_id_count: int = 0
    actual_visit_count: int = 0
    matched_case_id_count: int = 0      # Plan ထဲရော Actual ထဲရော ပါသော caseId
    unplanned_visit_count: int = 0      # Plan ထဲ မပါဘဲ သွားလာခဲ့သော caseId
    missed_plan_case_count: int = 0     # Plan ထဲ ပါသော်လည်း မသွားဖြစ်သော caseId

    # Rates (%)
    plan_compliance_rate_pct: float = 0.0   # matched / plan_case_id_count * 100
    unplanned_visit_rate_pct: float = 0.0   # unplanned / actual_visit_count * 100

    # Distance Comparison (meters)
    plan_distance_m: float = 0.0
    actual_distance_m: float = 0.0
    distance_variance_m: float = 0.0        # actual - plan
    distance_variance_pct: float = 0.0

    # Elapsed Time Comparison (seconds)
    plan_elapsed_time_sec: float = 0.0      # segment duration + visitDuration_sec
    actual_visit_elapsed_time_sec: float = 0.0  # last submit - first submit
    actual_route_moving_time_sec: float = 0.0   # DailyRoute actual_moving_time_sec
    time_variance_sec: float = 0.0

    # Route Overlap / Similarity
    overlap_buffer_m: float = 30.0
    overlap_distance_m: float = 0.0
    route_overlap_ratio_pct: float = 0.0    # overlap_distance / plan_distance * 100

    # Sequence Adherence
    in_sequence_match_count: int = 0        # Plan sequence အတိုင်း အမှန်တကယ် သွားခဲ့မှု


# ============================================================
# VISIT vs PLAN COMPARISON LIST
# ============================================================
class SubmitLocationInfo(BaseSchema):
    latitude: float
    longitude: float
    accuracy: float
    timestamp: datetime


class VisitComparisonItem(BaseSchema):
    visit_id: int
    journal_id: int
    case_id: int

    submit_sequence_no: int                 # အမှန်တကယ် submit လုပ်ခဲ့သည့် အစဉ် (1, 2, 3...)
    plan_sequence_no: Optional[int] = None  # Plan ထဲမှ sequenceNo (မပါပါက None)
    is_in_plan: bool = False                # Plan ထဲ ပါ/မပါ

    plan_stop_id: Optional[int] = None
    collection_type: str
    photo_status: str
    submission_status: Optional[str] = None
    collection_status: str
    photo_url: Optional[str] = None

    plan_latitude: Optional[float] = None
    plan_longitude: Optional[float] = None
    submit_location: SubmitLocationInfo
    home_submit_distance_m: Optional[float] = None


# ============================================================
# GEOMETRY LAYERS
# ============================================================
class ComparisonMapLayers(BaseSchema):
    plan_route_geom: Optional[MultiLineStringGeometry] = None
    actual_route_geom: Optional[MultiLineStringGeometry] = None   # CONTINUOUS only
    overlap_route_geom: Optional[MultiLineStringGeometry] = None  # Plan နှင့် Actual ထပ်တူကျသော အပိုင်း


# ============================================================
# MAIN API RESPONSE
# ============================================================
class PlanVsActualResponse(BaseSchema):
    summary: PlanVsActualSummary
    visits: list[VisitComparisonItem] = Field(default_factory=list)
    layers: ComparisonMapLayers = Field(default_factory=ComparisonMapLayers)