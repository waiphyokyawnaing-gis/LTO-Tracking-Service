from datetime import datetime
from sqlalchemy import select, and_, or_, desc, asc
from sqlalchemy.ext.asyncio import AsyncSession
from zoneinfo import ZoneInfo
from app.core.constants import TrackingMovementStatus, MovementConfidence
from app.services.distance_service import DistanceService
from app.config import settings
from app.models.tracking import TrackingHistory


TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone


def ensure_myanmar_time(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        # Incoming value is already Myanmar local time
        return dt.replace(tzinfo=TIMEZONE).replace(tzinfo=None)

    # If it already has a timezone, convert it to Myanmar time
    return dt.astimezone(TIMEZONE).replace(tzinfo=None)

def calculate_tracking_metrics(
    previous_point,
    current_point
):
    """
    Compare previous GPS point
    with current GPS point.
    """
    service = DistanceService()

    # ---------------------------------------------------------
    # No previous point
    # ---------------------------------------------------------

    if previous_point is None:

        return {
            "duration_sec":0,
            "distance_m":0,
            "calculated_speed_kmh":0,
            "movement_status": None,
            "movement_confidence": None,
            "trackingPointType": current_point.get("trackingPointType", "TRACKING")
        }

    # ---------------------------------------------------------
    # Calculate time gap
    # ---------------------------------------------------------
    current_point["dtTracked"] = ensure_myanmar_time(current_point["dtTracked"])
    previous_point["dtTracked"] = ensure_myanmar_time(previous_point["dtTracked"])
    
    duration_sec = int(
        (
            current_point["dtTracked"]
            -
            previous_point["dtTracked"]
        ).total_seconds()
    )

    # ---------------------------------------------------------
    # Calculate beeline distance
    # ---------------------------------------------------------
    distance_m = service.haversine_meters( 
        previous_point["trackingLatitude"],
        previous_point["trackingLongitude"],
        current_point["trackingLatitude"],
        current_point["trackingLongitude"]
    )

    # ---------------------------------------------------------
    # Calculate speed
    # ---------------------------------------------------------
    if duration_sec > 0:

        speed_kmh = round(
            distance_m / duration_sec * 3.6,
            2
        )
    else:
        speed_kmh = 0


    trackingAccuracy = current_point.get("trackingAccuracy")
    duration_sec = duration_sec  

    movement_status = classify_movement(
        speed_kmh=speed_kmh,
        distance_m=distance_m,
        duration_sec=duration_sec,
        trackingAccuracy=trackingAccuracy
    )

    movement_confidence = calculate_movement_confidence(
        speed_kmh=speed_kmh,
        distance_m=distance_m,
        duration_sec=duration_sec,
        trackingAccuracy=trackingAccuracy,
        movement_status=movement_status
    )    

    return {
        "duration_sec": duration_sec,
        "distance_m": distance_m,
        "calculated_speed_kmh": speed_kmh,
        "movement_status": movement_status.value,
        "movement_confidence": movement_confidence,
        "trackingPointType": current_point.get("trackingPointType", "TRACKING")
    }

def classify_movement(
    speed_kmh: float,
    distance_m: float,
    duration_sec: int,
    trackingAccuracy: float,
) -> TrackingMovementStatus:

    # ----------------------------------------------------
    # 1. Poor GPS accuracy
    # ----------------------------------------------------
    if trackingAccuracy is not None and trackingAccuracy > settings.GPS_MAX_ACCURACY_M:
        if (
            distance_m < trackingAccuracy * 1.5
            and speed_kmh <= settings.STOP_MAX_SPEED_KMH
        ):
            return TrackingMovementStatus.GPS_UNRELIABLE

    # ----------------------------------------------------
    # 2. Physically impossible movement
    # ----------------------------------------------------
    if speed_kmh > settings.GPS_JUMP_SPEED_KMH:
        return TrackingMovementStatus.GPS_JUMP

    # ----------------------------------------------------
    # 3. Significant tracking gap
    # ----------------------------------------------------
    if duration_sec > settings.OFFLINE_SEC:
        return TrackingMovementStatus.OFFLINE

    # ----------------------------------------------------
    # 4. Stationary
    # ----------------------------------------------------
    stationary_radius = max(
        settings.STOP_MAX_DRIFT_METERS,
        trackingAccuracy * 1.5,
    )

    stationary_radius = min(
        stationary_radius,
        settings.STOP_MAX_DRIFT_METERS * 2,
    )

    if (
        speed_kmh <= settings.STOP_MAX_SPEED_KMH
        and distance_m <= stationary_radius
    ):
        return TrackingMovementStatus.STATIONARY

    # ----------------------------------------------------
    # 5. Walking
    # ----------------------------------------------------
    if (
        speed_kmh <= settings.WALK_MAX_SPEED_KMH
        and distance_m >= settings.WALK_MIN_DISTANCE_METERS
    ):

        if distance_m > settings.WALK_MAX_REASONABLE_DISTANCE_METERS:
            return TrackingMovementStatus.UNREASONABLE_MOVEMENT

        return TrackingMovementStatus.WALKING

    # ----------------------------------------------------
    # 6. Urban movement
    # ----------------------------------------------------
    if (
        speed_kmh <= settings.URBAN_MAX_SPEED_KMH
        and distance_m >= settings.URBAN_MIN_DISTANCE_METERS
    ):
        return TrackingMovementStatus.URBAN

    # ----------------------------------------------------
    # 7. Highway / road movement
    # ----------------------------------------------------
    if (
        speed_kmh <= settings.HIGHWAY_MAX_SPEED_KMH
        and distance_m >= settings.HIGHWAY_MIN_DISTANCE_METERS
    ):
        return TrackingMovementStatus.HIGHWAY

    # ----------------------------------------------------
    # 8. Fast movement
    # ----------------------------------------------------
    if speed_kmh <= settings.FAST_MAX_SPEED_KMH:
        return TrackingMovementStatus.FAST

    # ----------------------------------------------------
    # 9. Fallback
    # ----------------------------------------------------
    return TrackingMovementStatus.GPS_UNRELIABLE

def calculate_movement_confidence(
    speed_kmh: float,
    distance_m: float,
    duration_sec: int,
    trackingAccuracy: float,
    movement_status: TrackingMovementStatus,
) -> MovementConfidence:

    score = 0.0

    # =========================================================
    # 1. Movement status
    #
    # Start with the reliability of the classification itself.
    # =========================================================
    if movement_status == TrackingMovementStatus.GPS_JUMP:
        return MovementConfidence.UNCERTAIN

    elif movement_status == TrackingMovementStatus.GPS_UNRELIABLE:
        score -= 2.0

    elif movement_status == TrackingMovementStatus.OFFLINE:
        score -= 1.5

    elif movement_status == TrackingMovementStatus.UNREASONABLE_MOVEMENT:
        score -= 1.0

    else:
        score += 1

    # =========================================================
    # 2. GPS trackingAccuracy
    #
    # trackingAccuracy represents GPS quality.
    # It supports the confidence calculation but should
    # never determine movement confidence by itself.
    # =========================================================

    if trackingAccuracy <= 10:
        score += 2.0

    elif trackingAccuracy <= 25:
        score += 1.5

    elif trackingAccuracy <= 50:
        score += 1.0

    elif trackingAccuracy <= 100:
        score += 0.5

    elif trackingAccuracy <= 200:
        score -= 0.5

    else:
        score -= 1.0


    # =========================================================
    # 3. Movement Ratio
    #
    # distance / trackingAccuracy indicates how significant the
    # observed displacement is compared with reported GPS
    # uncertainty.
    #
    # This is supporting evidence only.
    # =========================================================

    if trackingAccuracy > 0:

        movement_ratio = distance_m / trackingAccuracy

        if movement_ratio >= 10:
            score += 1.5

        elif movement_ratio >= 5:
            score += 1.0

        elif movement_ratio >= 2:
            score += 0.5

        # Do not penalize ratio < 1 automatically.
        #
        # Example:
        # distance = 15m
        # trackingAccuracy = 30m
        #
        # This can simply mean that the observed movement
        # is within GPS uncertainty.


    # =========================================================
    # 4. Speed Plausibility
    # speed is one of the strongest movement indicators.
    # =========================================================

    if speed_kmh > settings.GPS_JUMP_SPEED_KMH:
        score -= 3.0

    elif movement_status == TrackingMovementStatus.STATIONARY:
        if speed_kmh <= settings.STOP_MAX_SPEED_KMH:
            score += 1.5
        else:
            score -= 1.0

    elif movement_status == TrackingMovementStatus.WALKING:
        if speed_kmh <= settings.WALK_MAX_SPEED_KMH:
            score += 1.5
        else:
            score -= 1.0

    elif movement_status in (
        TrackingMovementStatus.URBAN,
        TrackingMovementStatus.HIGHWAY,
        TrackingMovementStatus.FAST,
    ):
        if speed_kmh <= settings.FAST_MAX_SPEED_KMH:
            score += 1.5

    # ======================================================
    # 5. Collection interval
    #
    # normal collection intrval is approximately 2 minutes.
    #
    # A delay should reduce confidence, but should Not
    # automatically mean that the GPS movement is wrong.
    # ======================================================
    if duration_sec <= settings.TRACKING_NORMAL_INTERVAL_SEC:
        score += 1.0

    elif duration_sec <= settings.TRACKING_DELAY_SEC:
        # Minor delay
        score += 0.0

    elif duration_sec >= settings.TRACKING_DELAY_SEC:
        # Significant delay
        score -= 1.0

    else:
        # Major tracking jgap
        score -= 2.0

    # =====================================================
    # 6. Stationary-specific validation
    # =====================================================
    if movement_status == TrackingMovementStatus.STATIONARY:

        stationary_radius = max(
            settings.STOP_MAX_DRIFT_METERS,
            trackingAccuracy * 1.5,
        )
        stationary_radius = min(
            stationary_radius, 
            settings.STOP_MAX_DRIFT_METERS * 2,
        )
        if distance_m <= stationary_radius:
            score += 1.0

        elif distance_m > stationary_radius * 2:
            score -= 1.5

    #=====================================================
    # 7. Long walking distance
    #
    # This is a vusiness reasonableness factor.
    # ====================================================
    if (
        movement_status == TrackingMovementStatus.UNREASONABLE_MOVEMENT
        and distance_m >= settings.WALK_MAX_REASONABLE_DISTANCE_METERS
    ):
        score -= 1.0

    # ====================================================
    # 8. Convert score to confidence
    # ====================================================
    if score >= 6:
        return MovementConfidence.HIGH.value
    elif score >= 3:
        return MovementConfidence.MEDIUM.value
    elif score >= 1:
        return MovementConfidence.LOW.value
    return MovementConfidence.UNCERTAIN.value

def build_tracking_point(record):
    """Convert TrackingHistory model into calculation input."""

    if record is None:
        return None

    return {
        "trackingLatitude": record.trackingLatitude,
        "trackingLongitude": record.trackingLongitude,
        "trackingAccuracy": record.trackingAccuracy,
        "dtTracked": record.dtTracked
    }


async def update_tracking_metrics(
    db: AsyncSession,
    tracking_record: TrackingHistory
):
    """
    Recalculate metrics for an inserted PHOTO/SUBMIT point
    and its immediate following history point.

    All timestamps are Myanmar local naive datetime.
    """
    person_id = tracking_record.personTracked
    event_time = tracking_record.dtTracked
    event_id = tracking_record.trackingId

    # =====================================================
    # 1. FIND PREVIOUS POINT (ABOVE)
    # =====================================================
    previous_stmt = (
        select(TrackingHistory)
        .where(
            TrackingHistory.personTracked == person_id,
            or_(
                TrackingHistory.dtTracked < event_time,
                and_(
                    TrackingHistory.dtTracked == event_time,
                    TrackingHistory.trackingId < event_id
                )
            )
        )
        .order_by(
            desc(TrackingHistory.dtTracked),
            desc(TrackingHistory.trackingId)
        )
        .limit(1)
    )
    previous_result = await db.execute(previous_stmt)
    previous_record = previous_result.scalar_one_or_none()

    # =====================================================
    # 2. FIND NEXT POINT (BELOW)
    # =====================================================
    next_stmt = (
        select(TrackingHistory)
        .where(
            TrackingHistory.personTracked == person_id,
            or_(
                TrackingHistory.dtTracked > event_time,
                and_(
                    TrackingHistory.dtTracked == event_time,
                    TrackingHistory.trackingId > event_id
                )
            )
        )
        .order_by(
            asc(TrackingHistory.dtTracked),
            asc(TrackingHistory.trackingId)
        )
        .limit(1)
    )
    next_result = await db.execute(next_stmt)
    next_record = next_result.scalar_one_or_none()

    # =====================================================
    # 3. CALCULATE INSERTED EVENT METRICS
    # =====================================================
    previous_point = (
        build_tracking_point(previous_record)
        if previous_record is not None
        else None
    )
    current_point = build_tracking_point(tracking_record)

    event_metrics = calculate_tracking_metrics(
        previous_point,
        current_point
    )

    now = datetime.now(ZoneInfo("Asia/Yangon")).replace(tzinfo=None)

    # Update PHOTO/SUBMIT record
    tracking_record.duration_sec = event_metrics["duration_sec"]
    tracking_record.distance_m = event_metrics["distance_m"]
    tracking_record.calculated_speed_kmh = event_metrics["calculated_speed_kmh"]
    tracking_record.movement_status = event_metrics["movement_status"]
    tracking_record.movement_confidence = event_metrics["movement_confidence"]
    tracking_record.dtUpdated = now

    # =====================================================
    # 4. RECALCULATE NEXT HISTORY POINT
    # =====================================================
    # =====================================================
    # 4. RECALCULATE NEXT HISTORY POINT
    # =====================================================
    next_metrics = None

    if next_record is not None:
        next_point = build_tracking_point(next_record)

        next_metrics = calculate_tracking_metrics(
            current_point,
            next_point
        )

        next_record.duration_sec = next_metrics["duration_sec"]
        next_record.distance_m = next_metrics["distance_m"]
        next_record.calculated_speed_kmh = next_metrics["calculated_speed_kmh"]
        next_record.movement_status = next_metrics["movement_status"]
        next_record.movement_confidence = next_metrics["movement_confidence"]
        next_record.dtUpdated = now

    return {
        "eventTrackingId": tracking_record.trackingId,
        "eventType": tracking_record.trackingPointType,
        "previousTrackingId": (
            previous_record.trackingId if previous_record else None
        ),
        "nextTrackingId": (
            next_record.trackingId if next_record else None
        ),
        "eventMetrics": event_metrics,
        "nextMetrics": next_metrics
    }