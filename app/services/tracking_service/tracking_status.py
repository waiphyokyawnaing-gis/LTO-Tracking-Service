from datetime import datetime
from sqlalchemy import select, and_, or_, desc, asc, literal, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from zoneinfo import ZoneInfo
from app.core.constants import TrackingMovementStatus, MovementConfidence
from app.services.distance_service import DistanceService
from app.config import settings
from app.models.tracking import TrackingHistory
from app.services.tracking_route.constant import JUMP_STATUSES


TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone


def ensure_myanmar_time(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        # Incoming value is already Myanmar local time
        return dt.replace(tzinfo=TIMEZONE).replace(tzinfo=None)

    # If it already has a timezone, convert it to Myanmar time
    return dt.astimezone(TIMEZONE).replace(tzinfo=None)


def calculate_tracking_metrics(
    previous_point,
    current_point,
):
    """
    Compare previous GPS point with current GPS point.
    """
    service = DistanceService()

    # ---------------------------------------------------------
    # No previous point
    # ---------------------------------------------------------
    if previous_point is None:
        return {
            "duration_sec": 0,
            "distance_m": 0,
            "calculated_speed_kmh": 0,
            "movement_status": None,
            "movement_confidence": None,
            "trackingPointType": current_point.get("trackingPointType", "TRACKING"),
        }

    # ---------------------------------------------------------
    # Calculate time gap
    # ---------------------------------------------------------
    current_point["dtTracked"] = ensure_myanmar_time(current_point["dtTracked"])
    previous_point["dtTracked"] = ensure_myanmar_time(previous_point["dtTracked"])

    duration_sec = int(
        (current_point["dtTracked"] - previous_point["dtTracked"]).total_seconds()
    )

    # ---------------------------------------------------------
    # Calculate beeline distance
    # ---------------------------------------------------------
    distance_m = service.haversine_meters(
        previous_point["trackingLatitude"],
        previous_point["trackingLongitude"],
        current_point["trackingLatitude"],
        current_point["trackingLongitude"],
    )

    # ---------------------------------------------------------
    # Calculate speed
    # ---------------------------------------------------------
    if duration_sec > 0:
        speed_kmh = round(distance_m / duration_sec * 3.6, 2)
    else:
        speed_kmh = 0.0

    trackingAccuracy = current_point.get("trackingAccuracy")

    movement_status = classify_movement(
        speed_kmh=speed_kmh,
        distance_m=distance_m,
        duration_sec=duration_sec,
        trackingAccuracy=trackingAccuracy,
    )

    movement_confidence = calculate_movement_confidence(
        speed_kmh=speed_kmh,
        distance_m=distance_m,
        duration_sec=duration_sec,
        trackingAccuracy=trackingAccuracy,
        movement_status=movement_status,
    )

    return {
        "duration_sec": duration_sec,
        "distance_m": distance_m,
        "calculated_speed_kmh": speed_kmh,
        "movement_status": movement_status.value,
        "movement_confidence": movement_confidence,
        "trackingPointType": current_point.get("trackingPointType", "TRACKING"),
    }


def classify_movement(
    speed_kmh: float,
    distance_m: float,
    duration_sec: int,
    trackingAccuracy: float | None,
) -> TrackingMovementStatus:
    accuracy = float(trackingAccuracy) if trackingAccuracy is not None else 0.0

    # ----------------------------------------------------
    # 1. Physically impossible movement (always catch jumps first)
    # ----------------------------------------------------
    if speed_kmh > settings.GPS_JUMP_SPEED_KMH:
        return TrackingMovementStatus.GPS_JUMP

    # ----------------------------------------------------
    # 2. Significant tracking gap
    # ----------------------------------------------------
    if duration_sec > settings.OFFLINE_SEC:
        return TrackingMovementStatus.OFFLINE

    # ----------------------------------------------------
    # 3. Poor GPS accuracy -> immediately mark unreliable
    #    to filter out cell-tower drift / far jumps
    # ----------------------------------------------------
    if trackingAccuracy is not None and accuracy > settings.GPS_MAX_ACCURACY_M:
        return TrackingMovementStatus.GPS_UNRELIABLE

    # ----------------------------------------------------
    # 4. Stationary
    # ----------------------------------------------------
    stationary_radius = max(
        settings.STOP_MAX_DRIFT_METERS,
        accuracy * 1.5,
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
    trackingAccuracy: float | None,
    movement_status: TrackingMovementStatus,
) -> MovementConfidence:
    score = 0.0
    accuracy = float(trackingAccuracy) if trackingAccuracy is not None else 0.0

    # 1. Movement status
    if movement_status == TrackingMovementStatus.GPS_JUMP:
        return MovementConfidence.UNCERTAIN
    elif movement_status == TrackingMovementStatus.GPS_UNRELIABLE:
        score -= 2.0
    elif movement_status == TrackingMovementStatus.OFFLINE:
        score -= 1.5
    elif movement_status == TrackingMovementStatus.UNREASONABLE_MOVEMENT:
        score -= 1.0
    else:
        score += 1.0

    # 2. GPS trackingAccuracy
    if trackingAccuracy is None:
        score -= 0.5
    elif accuracy <= 10:
        score += 2.0
    elif accuracy <= 25:
        score += 1.5
    elif accuracy <= 50:
        score += 1.0
    elif accuracy <= 100:
        score += 0.5
    elif accuracy <= 200:
        score -= 0.5
    else:
        score -= 1.0

    # 3. Movement Ratio (distance / trackingAccuracy)
    if accuracy > 0:
        movement_ratio = distance_m / accuracy
        if movement_ratio >= 10:
            score += 1.5
        elif movement_ratio >= 5:
            score += 1.0
        elif movement_ratio >= 2:
            score += 0.5

    # 4. Speed Plausibility
    if speed_kmh > settings.GPS_JUMP_SPEED_KMH:
        score -= 3.0
    elif movement_status == TrackingMovementStatus.STATIONARY:
        score += 1.5 if speed_kmh <= settings.STOP_MAX_SPEED_KMH else -1.0
    elif movement_status == TrackingMovementStatus.WALKING:
        score += 1.5 if speed_kmh <= settings.WALK_MAX_SPEED_KMH else -1.0
    elif movement_status in (
        TrackingMovementStatus.URBAN,
        TrackingMovementStatus.HIGHWAY,
        TrackingMovementStatus.FAST,
    ):
        if speed_kmh <= settings.FAST_MAX_SPEED_KMH:
            score += 1.5

    # 5. Collection interval (fixed overlapping condition)
    if duration_sec <= settings.TRACKING_NORMAL_INTERVAL_SEC:
        score += 1.0
    elif duration_sec <= settings.TRACKING_DELAY_SEC:
        # Minor delay
        score += 0.0
    elif duration_sec <= settings.OFFLINE_SEC:
        # Significant delay
        score -= 1.0
    else:
        # Major tracking gap
        score -= 2.0

    # 6. Stationary-specific validation
    if movement_status == TrackingMovementStatus.STATIONARY:
        stationary_radius = max(
            settings.STOP_MAX_DRIFT_METERS,
            accuracy * 1.5,
        )
        stationary_radius = min(
            stationary_radius,
            settings.STOP_MAX_DRIFT_METERS * 2,
        )
        if distance_m <= stationary_radius:
            score += 1.0
        elif distance_m > stationary_radius * 2:
            score -= 1.5

    # 7. Long walking distance
    if (
        movement_status == TrackingMovementStatus.UNREASONABLE_MOVEMENT
        and distance_m >= settings.WALK_MAX_REASONABLE_DISTANCE_METERS
    ):
        score -= 1.0

    # 8. Convert score to confidence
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
        "dtTracked": record.dtTracked,
    }


def _apply_metrics(record: TrackingHistory, metrics: dict, now: datetime) -> None:
    record.duration_sec = metrics["duration_sec"]
    record.distance_m = metrics["distance_m"]
    record.calculated_speed_kmh = metrics["calculated_speed_kmh"]
    record.movement_status = metrics["movement_status"]
    record.movement_confidence = metrics["movement_confidence"]
    record.dtUpdated = now


async def update_tracking_metrics(
    db: AsyncSession,
    tracking_record: TrackingHistory,
):
    """
    Recalculate metrics for an inserted PHOTO/SUBMIT point
    and its immediate following history point (unless the
    inserted point is classified as a GPS jump).

    All timestamps are Myanmar local naive datetime.
    """
    person_id = tracking_record.personTracked
    event_time = tracking_record.dtTracked
    event_id = tracking_record.trackingId

    prev_subq = (
        select(TrackingHistory, literal("prev").label("rel"))
        .where(
            TrackingHistory.personTracked == person_id,
            TrackingHistory.movement_status.notin_(JUMP_STATUSES),
            or_(
                TrackingHistory.dtTracked < event_time,
                and_(
                    TrackingHistory.dtTracked == event_time,
                    TrackingHistory.trackingId < event_id,
                ),
            ),
        )
        .order_by(
            desc(TrackingHistory.dtTracked),
            desc(TrackingHistory.trackingId),
        )
        .limit(1)
    )

    next_subq = (
        select(TrackingHistory, literal("next").label("rel"))
        .where(
            TrackingHistory.personTracked == person_id,
            or_(
                TrackingHistory.dtTracked > event_time,
                and_(
                    TrackingHistory.dtTracked == event_time,
                    TrackingHistory.trackingId > event_id,
                ),
            ),
        )
        .order_by(
            asc(TrackingHistory.dtTracked),
            asc(TrackingHistory.trackingId),
        )
        .limit(1)
    )

    combined_stmt = union_all(prev_subq, next_subq)
    result = await db.execute(combined_stmt)

    previous_record = None
    next_record = None
    for row in result.all():
        if row.rel == "prev":
            previous_record = row[0]
        elif row.rel == "next":
            next_record = row[0]

    now = datetime.now(TIMEZONE).replace(tzinfo=None)

    previous_point = (
        build_tracking_point(previous_record)
        if previous_record is not None
        else None
    )
    current_point = build_tracking_point(tracking_record)

    event_metrics = calculate_tracking_metrics(previous_point, current_point)
    _apply_metrics(tracking_record, event_metrics, now)

    next_metrics = None
    is_jump = (tracking_record.movement_status or "").upper() in JUMP_STATUSES

    if next_record is not None and not is_jump:
        next_point = build_tracking_point(next_record)
        next_metrics = calculate_tracking_metrics(current_point, next_point)
        _apply_metrics(next_record, next_metrics, now)

    return {
        "eventTrackingId": event_id,
        "eventType": tracking_record.trackingPointType,
        "previousTrackingId": previous_record.trackingId if previous_record else None,
        "nextTrackingId": (
            next_record.trackingId if (next_record and not is_jump) else None
        ),
        "eventMetrics": event_metrics,
        "nextMetrics": next_metrics,
    }