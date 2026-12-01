from app.config import settings

def calculate_max_reasonable_distance(elapsed_seconds: int) -> float:
    elapsed_hours = elapsed_seconds / 3600.0
    max_travel_distance_m = settings.MAX_REASONABLE_SPEED_KMH * elapsed_hours * 1000
    
    return max(
        settings.MIN_MOVEMENT_TOLERANCE_M,
        max_travel_distance_m
    )
