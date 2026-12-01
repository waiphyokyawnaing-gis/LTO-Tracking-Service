from app.config import settings
from app.core.constants import (
    HomeLocationStatus,
    VisitVerificationStatus,
    MovementStatus,
    SubmissionStatus,
    CollectionStatus
)

def determine_home_status(lat: float, lon: float, status_str: str) -> HomeLocationStatus:
    if lat is None or lon is None:
        return HomeLocationStatus.LOCATION_UNAVAILABLE
        
    status_upper = status_str.upper()
    if status_upper == "VERIFIED":
        return HomeLocationStatus.VERIFIED
    if status_upper == "ACTUAL_HOME":
        return HomeLocationStatus.ACTUAL_HOME
    if status_upper == "WARD_VILLAGE":
        return HomeLocationStatus.WARD_VILLAGE
        
    return HomeLocationStatus.LOCATION_UNAVAILABLE

def determine_movement_status(photo_submit_distance_m: float, elapsed_seconds: int, max_allowed_distance_m: float) -> MovementStatus:
    if photo_submit_distance_m is None or elapsed_seconds is None:
        return MovementStatus.MOVEMENT_NOT_CHECKED
        
    if elapsed_seconds < 0:
        return MovementStatus.PHOTO_TIME_AFTER_SUBMIT
        
    if elapsed_seconds <= settings.MIN_MOVEMENT_TIME_SEC and photo_submit_distance_m > settings.MIN_MOVEMENT_TOLERANCE_M:
        return MovementStatus.MOVEMENT_SUSPICIOUS
        
    if photo_submit_distance_m <= max_allowed_distance_m:
        return MovementStatus.MOVEMENT_REASONABLE
        
    return MovementStatus.MOVEMENT_SUSPICIOUS

def analyze_client_location(
    home_status: HomeLocationStatus,
    home_photo_distance_m: float,
    movement_status: MovementStatus,
    elapsed_seconds: int
) -> tuple[VisitVerificationStatus, SubmissionStatus, CollectionStatus]:
    """Business logic exclusively for FIELD_VISIT and CLIENT_PAID."""
    
    # 1. Determine Submission Timing
    submission_status = SubmissionStatus.ON_TIME
    if elapsed_seconds is not None and elapsed_seconds > settings.SUBMISSION_LATE_THRESHOLD_SEC:
        submission_status = SubmissionStatus.LATE

    # 2. Verify Client Location & Final Status
    
    # Both VERIFIED and ACTUAL_HOME use the strict 50m radius
    if home_status in {HomeLocationStatus.VERIFIED, HomeLocationStatus.ACTUAL_HOME}:
        if home_photo_distance_m is not None and home_photo_distance_m <= settings.LOCATION_HOME_RADIUS_M:
            visit_status = VisitVerificationStatus.VISIT_VERIFIED
            status = CollectionStatus.ACTUAL_LOCATION if submission_status == SubmissionStatus.ON_TIME else CollectionStatus.LATE_SUBMIT
        else:
            visit_status = VisitVerificationStatus.VISIT_NOT_VERIFIED
            status = CollectionStatus.REMOTE_SUBMIT if movement_status == MovementStatus.MOVEMENT_REASONABLE else CollectionStatus.OUTSIDE_ASSIGNED_AREA
            
    # WARD_VILLAGE uses the broader 500m radius
    elif home_status == HomeLocationStatus.WARD_VILLAGE:
        if home_photo_distance_m is not None and home_photo_distance_m <= settings.WARD_VILLAGE_RADIUS_M:
            visit_status = VisitVerificationStatus.VISIT_VERIFIED
            status = CollectionStatus.WARD_VILLAGE_LOCATION if submission_status == SubmissionStatus.ON_TIME else CollectionStatus.LATE_SUBMIT
        else:
            visit_status = VisitVerificationStatus.VISIT_NOT_VERIFIED
            status = CollectionStatus.OUTSIDE_ASSIGNED_AREA
            
    # LOCATION_UNAVAILABLE does not perform home distance checks
    else:
        visit_status = VisitVerificationStatus.HOME_VERIFICATION_UNAVAILABLE
        status = CollectionStatus.PHOTO_SUBMIT_MATCH if movement_status == MovementStatus.MOVEMENT_REASONABLE else CollectionStatus.UNVERIFIED

    return visit_status, submission_status, status

def analyze_remote_collection(movement_status: MovementStatus) -> tuple[VisitVerificationStatus, SubmissionStatus, CollectionStatus]:
    """Business logic exclusively for CASH_COLLECT."""
    
    visit_status = VisitVerificationStatus.NOT_REQUIRED
    submission_status = SubmissionStatus.NOT_CHECKED
    
    if movement_status == MovementStatus.MOVEMENT_REASONABLE:
        status = CollectionStatus.CASH_COLLECTED
    else:
        # It's either suspicious movement or photo taken after submit
        status = CollectionStatus.SUSPICIOUS_MOVEMENT
        
    return visit_status, submission_status, status