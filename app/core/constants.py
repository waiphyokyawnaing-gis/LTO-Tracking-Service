from enum import Enum, IntEnum

#====================================================
# TRACKING STATUS (for tbl_LitTrackingHistory)
#====================================================
class MovementConfidence(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MED"
    LOW = "LOW"
    UNCERTAIN = "UCT"
#====================================================
# MOVEMENT STATUS (for tbl_LitTrackingHistory)
#====================================================
class TrackingMovementStatus(str, Enum):
    START = "STA"
    STATIONARY = "STR"
    WALKING = "WLK"
    URBAN = "URB"
    HIGHWAY = "HWY"
    FAST = "FST"
    GPS_UNRELIABLE = "GUR"
    GPS_JUMP = "GPJ"
    OFFLINE = "OFL"
    UNREASONABLE_MOVEMENT = "URM"

#====================================================
# POINT STATUS (for tbl_LitTrackingHistory)
#====================================================
class TrackingPointType(str, Enum):
    TRACKING = "tracking"
    GEOTAG = "geotag"
    SUBMISSION = "submission"

#====================================================
# ROUTE STATUS (for tbl_LitTrackingRoute)
#====================================================
class TrackingRouteStatus(str, Enum):
    CONTINUOUS = "continuous"
    OFFLINE = "offline"
    JUMP = "jump"
    # INACCURATE = "inaccurate"

#====================================================
# OSRM service by travelmode 
#====================================================
class TravelMode(str, Enum):
    MOTORCYCLE = "MTC"
    CAR = "CAR"
    BICYCLE = "BIC"
    FOOT = "FOT"
    BUS_WALKING = "BSW"

# =====================================================
# GEOTAGGING / COLLECTION
# =====================================================

class CollectionType(str, Enum):
    FIELD_VISIT = "FVT"
    CLIENT_PAID = "CPD"
    CASH_COLLECT = "CSC"


class PhotoStatus(str, Enum):
    CLIENT_HOME = "HOM"
    CLIENT_WORKPLACE = "WRK"
    CLIENT_RELATION_HOME = "RHM"
    RECEIPT = "RCT"
    OTHERS = "OTH"


class HomeLocationStatus(str, Enum):
    HOME = "HOM"
    WARD_VILLAGE = "WVL"    
    LOCATION_UNAVAILABLE = "LUA"


class VisitVerificationStatus(str, Enum):
    VISIT_VERIFIED = "VFY"
    VISIT_NOT_VERIFIED = "NVF"
    HOME_VERIFICATION_UNAVAILABLE = "HUA"
    NOT_REQUIRED = "NRE"


class MovementStatus(str, Enum):
    MOVEMENT_REASONABLE = "RSN"
    MOVEMENT_SUSPICIOUS = "SPC"
    MOVEMENT_NOT_CHECKED = "NCK"
    PHOTO_TIME_AFTER_SUBMIT = "PAS"


class SubmissionStatus(str, Enum):
    ON_TIME = "ONT"
    LATE = "LAT"
    NOT_CHECKED = "NCK"


class CollectionStatus(str, Enum):
    ACTUAL_LOCATION = "ACT"
    WARD_VILLAGE_LOCATION = "WVL"
    LATE_SUBMIT = "LTS"
    REMOTE_SUBMIT = "RMS"
    PHOTO_SUBMIT_MATCH = "PSM"
    CASH_COLLECTED = "CCL"
    UNVERIFIED = "UNV"
    SUSPICIOUS_MOVEMENT = "SPM"
    OUTSIDE_ASSIGNED_AREA = "OAA"
    INVALID_PHOTO_LOCATION = "IPL"

# =====================================================
# ROUTE PLANNING
# =====================================================

class PlanStopStatus(str, Enum):
    PENDING = "PND"
    APPROVED = "APR"
    REJECTED = "REJ"


class PlanStatus(str, Enum):
    DRAFT = "DRF"
    SUBMITTED = "SUB"
    APPROVED = "APR"
    REJECTED = "REJ"


class RouteMode(str, Enum):
    LTO_ORDER = "LTO"
    OPTIMIZED = "OPT"


class StopType(IntEnum):
    START = 0
    CONTRACT = 1

class SpatialRelation(str, Enum):
    STOP_DIRECT = "STOP_DIRECT"
    STOP_NEAR = "STOP_NEAR"
    ROUTE_ONLY = "ROUTE_ONLY"
    NONE = "NONE"

# =====================================================
# TRACKING / ALERT
# =====================================================

class AlertStatus(str, Enum):
    OPEN = "OPN"
    CLOSED = "CLS"
    AUTO_CLOSED_EOD = "ACE"


class AlertType(str, Enum):
    GPS_OFFLINE_15M = "15M"
    GPS_OFFLINE_30M = "30M"
    GPS_OFFLINE_60M = "60M"
    GPS_OFFLINE_120M = "120M"


class AlertSeverity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MED"
    HIGH = "HIGH"
    CRITICAL = "CRT"


class StopStatus(str, Enum):
    OPEN = "OPN"
    CLOSED = "CLS"

class TravelUnit(str, Enum):
    DISTANCE = "meters" 
    DURATION = "seconds"

# ==============================================
# Suspicious Culprit
# ==============================================
class SusipciousCulprit(str, Enum):
    CONTINUOUS_ROUTE = "CTR"
    OFFLINE_ROUTE = "OFR"
    OFFLINE_POINT = "OFP"
    STOP_POINT = "STP"
    submission = "SUB"
    geotag = "PTP"

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()