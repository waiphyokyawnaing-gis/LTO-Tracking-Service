from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import Integer, Float, DateTime, Column, Index, String, Date
from app.database import Base
from app.core.constants import TrackingPointType
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class TrackingCurrent(Base):
    __tablename__ = "tbl_LitTrackingCurrent"

    personTracked = Column(Integer, primary_key=True, index=True)
    currentLatitude = Column(Float, nullable=False)
    currentLongitude = Column(Float, nullable=False)
    trackingAccuracy = Column(Float, nullable=False)
    trackingHeading = Column(Integer, nullable=True)
    batteryPercentage = Column(Integer, nullable=True)
    trackingSpeed = Column(Float, nullable=True)
    dtTracked = Column(DateTime(timezone=False), nullable=False, index=True)
    dtUpdated = Column(DateTime(timezone=False), 
                       nullable=False, 
                       default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None))

    

class TrackingHistory(Base):
    __tablename__ = "tbl_LitTrackingHistory"

    trackingId = Column(Integer, primary_key=True, autoincrement=True)
    personTracked = Column(Integer, nullable=False, index=True)
    trackingLatitude = Column(Float, nullable=False)
    trackingLongitude = Column(Float, nullable=False)
    trackingAccuracy = Column(Float, nullable=True)
    trackingSpeed = Column(Float, nullable=True)
    trackingHeading = Column(Float, nullable=True)
    batteryPercentage = Column(Integer, nullable=True)
    checkStatus = Column(String(5), nullable=True)
    duration_sec = Column(Integer)
    distance_m = Column(Float)
    calculated_speed_kmh = Column(Float)
    movement_status = Column(String(3), nullable=True)
    movement_confidence = Column(String(4), nullable=True)
    trackingPointType = Column(String(10), default=TrackingPointType.TRACKING.value, nullable=False)
    dtTracked = Column(DateTime(timezone=False), nullable=False, index=True)
    dtUpdated = Column(DateTime(timezone=False), 
                       nullable=False, 
                       default=lambda: datetime.now(TIMEZONE).replace(tzinfo=None))

    __table_args__ = (
        Index("idx_tracking_history_person_time", "personTracked", "dtTracked"),
    )


