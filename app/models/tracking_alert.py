from datetime import datetime, timezone
from sqlalchemy import Column, Integer, Float, DateTime, String, Index
from app.database import Base
from app.core.constants import AlertStatus

class TrackingAlert(Base):
    __tablename__ = "tbl_lto_tracking_alert"

    id = Column(Integer, primary_key=True, autoincrement=True)
    lto_id = Column(Integer, nullable=False, index=True)
    alert_type = Column(String(50), nullable=False)
    severity = Column(String(20), nullable=False)
    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True), nullable=True)
    duration_sec = Column(Integer, nullable=False, default=0)
    tracking_latitude = Column(Float, nullable=True)
    tracking_longitude = Column(Float, nullable=True)
    status = Column(String(20), nullable=False, default=AlertStatus.OPEN.value, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("idx_alert_lto_open", "lto_id", "status"),
    )