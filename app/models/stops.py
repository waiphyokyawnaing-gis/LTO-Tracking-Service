from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import Column, Integer, Float, DateTime, String
from app.database import Base
from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    Float,
    String,
    DateTime
)
from app.config import settings


TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class LitDelayOfflineTracking(Base):
    __tablename__ = "tbl_LitDelayOfflineTracking"

    # =====================================================
    # Primary Key
    # =====================================================
    id = Column(Integer, primary_key=True, autoincrement=True)

    # =====================================================
    # LTO Information
    # =====================================================
    personTracked = Column(Integer, nullable=False, index=True)

    # STOP / OFFLINE / GPS_DELAY
    eventType = Column(String(30), nullable=False, index=True)

    # OPEN / CLOSED
    status = Column(
        String(20),
        nullable=False,
        default="OPEN",
        index=True,
    )

    # =====================================================
    # Location Information
    # =====================================================
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)

    # =====================================================
    # Event Time Information
    # =====================================================
    startTime = Column(DateTime(timezone=False), nullable=False)
    endTime = Column(DateTime(timezone=False), nullable=True)

    duration_sec = Column(Integer, nullable=False, default=0)

    # =====================================================
    # Tracking Reference
    # =====================================================
    startTrackingId = Column(Integer, nullable=True)
    endTrackingId = Column(Integer, nullable=True)

    # =====================================================
    # STOP-specific Information
    # =====================================================
    stopType = Column(String(30), nullable=True)

    # YES / NO or other business-defined values
    visitedClient = Column(String(20), nullable=True)

    # =====================================================
    # OFFLINE / DELAY-specific Information
    # =====================================================
    alertType = Column(String(50), nullable=True)
    # severity = Column(String(20), nullable=True)

    # =====================================================
    # Audit Information
    # =====================================================
    createdAt = Column(
        DateTime(timezone=False),
        nullable=False,
        default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None),
    )

    updatedAt = Column(
        DateTime(timezone=False),
        nullable=False,
        default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None),
        onupdate=lambda: datetime.now(TIMEZONE).replace(tzinfo=None),
    )

    