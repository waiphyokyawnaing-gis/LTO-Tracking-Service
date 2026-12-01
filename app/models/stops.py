from datetime import datetime, timezone
from sqlalchemy import Column, Integer, Float, DateTime, String, Index
from geoalchemy2 import Geometry
from app.database import Base
from app.core.constants import StopStatus

class Stop(Base):
    __tablename__ = "tbl_lto_stops"

    stop_id = Column(Integer, primary_key=True, autoincrement=True)
    lto_id = Column(Integer, nullable=False, index=True)
    stop_latitude = Column(Float, nullable=False)
    stop_longitude = Column(Float, nullable=False)

    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True), nullable=True)
    duration_sec = Column(Integer, nullable=False, default=0)

    start_tracking_id = Column(Integer, nullable=False)
    end_tracking_id = Column(Integer, nullable=True)

    status = Column(
        String(20),
        nullable=False,
        default=StopStatus.OPEN.value,
        index=True,
    )

    stop_type = Column(String(20), nullable=True)
    visited_client = Column(String(20), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        Index("idx_stop_lto_open", "lto_id", "status"),
    )