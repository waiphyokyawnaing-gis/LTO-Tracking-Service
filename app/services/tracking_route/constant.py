from app.core.constants import TrackingMovementStatus



JUMP_STATUSES = {
    TrackingMovementStatus.GPS_JUMP.value,
    TrackingMovementStatus.GPS_UNRELIABLE.value,
    TrackingMovementStatus.UNREASONABLE_MOVEMENT.value,
}