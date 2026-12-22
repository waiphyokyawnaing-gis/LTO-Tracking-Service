from datetime import date
from zoneinfo import ZoneInfo
from app.config import settings


TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone   

ALGORITHM_VERSION = "v1.0.0"
  

class SuspiciousScoreModel:
    def __init__(self):
        pass
    
    # =========================================================
    # SCORING FUNCTIONS (MATCHING SCORING TABLE)
    # =========================================================
    # 1. OSRM travel time score
    # =========================================================
    @staticmethod
    def _score_osrm_travel_time(duration_sec: float, delay_time_sec: float) -> float:
        """
        Spatial Evidence (25 pts):
        >= 5 min: 25 | <5-3 min: 18 | <3-0 min: 10 | =0 min: 5 | <0 min: 0
        """
        extra_time_sec = delay_time_sec - (duration_sec * 1.5)

        if extra_time_sec < 0:
            return 0.0
        if extra_time_sec == 0:
            return 5.0
        if extra_time_sec <= 180:
            return 10.0
        if extra_time_sec <= 300:
            return 18.0
        return 25.0

    # =========================================================
    # 2. Distance score
    # =========================================================

    @staticmethod
    def _score_distance_from_feature(distance_m: float) -> float:
        """
        Spatial Evidence (15 pts):
        <= 100 m: 15 | >100-200 m: 10 | >200-300 m: 5 | >100 m: 0
        """
        if distance_m <= 100:
            return 15.0
        if distance_m <= 200:
            return 10.0
        if distance_m <= 300:
            return 5.0
        return 0.0

    # ========================================================
    # 3. Delay Score 
    # ========================================================
    @staticmethod
    def _score_delay_duration(delay_sec: float) -> float:
        """
        Behavioral Evidence (10 pts):
        > 10 min: 10 | 5-10 min: 7 | 2-5 min: 4 | < 2 min: 0
        """
        if delay_sec > 900:
            return 10.0
        if delay_sec >= 600:
            return 7.0
        if delay_sec >= 300:
            return 4.0
        return 0.0

    # =========================================================
    # 4. Priority score
    # =========================================================
    @staticmethod
    def _score_priority(priority: int | None) -> int:
        """
        Business Evidence (8 pts):
        1 -> 8 | 2 -> 6 | 3 -> 4 | 4 -> 2 | 5 -> 0
        """
        mapping = {1: 8, 2: 6, 3: 4, 4: 2, 5: 0}
        return mapping.get(priority or 5, 0)
    # =========================================================
    # 6. Duedate score
    # =========================================================
    @staticmethod
    def _score_payment_due(due_date: date | None, visit_date: date) -> tuple[int, str]:
        """
        Business Evidence (7 pts):
        Overdue: 7 | Due Today: 5 | Due within 3 days: 3 | Not Due: 0
        """
        if due_date is None:
            return 0, "NOT_DUE"

        due_day = due_date
        days_diff = (visit_date - due_day).days

        if days_diff == 0:
            return 7, "DUE_TODAY"
        if days_diff <= 3:
            return 5, "OVERDUE"
        if days_diff <= 5:
            return 3, "DUE_WITHIN_5_DAYS"
        return 0, "NOT_DUE"
    # =========================================================
    # 7. Visit history score
    # =========================================================
    @staticmethod
    def _score_visit_history(past_visit_count: int) -> tuple[int, str]:
        """
        Business Evidence (5 pts):
        Frequently collected (>=3): 5 | Occasionally collected (1-2): 2 | Rarely (0): 0
        """
        if past_visit_count >= 3:
            return 5, "FREQUENTLY_COLLECTED"
        if past_visit_count >= 1:
            return 2, "OCCASIONALLY_COLLECTED"
        return 0, "RARELY_COLLECTED"
    
    # =========================================================
    # 8. Classify Suspicion Level rely on above scores
    # =========================================================
    @staticmethod
    def _classify_suspicion_level(total_score: float) -> str:
        # Max total score = 90 (40 Spatial + 30 Behavioral + 20 Business)
        if total_score >= 90:
            return "CRITICAL"
        if total_score >= 75:
            return "HIGH"
        if total_score >= 60:
            return "MEDIUM"
        if total_score >= 40:
            return "LOW"
        if total_score < 40:
            return "Very LOW"
        return "Very LOW"
